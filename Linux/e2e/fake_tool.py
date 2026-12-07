#!/usr/bin/env python3
"""Test stand-ins for the external programs that yapd launches.

The end-to-end harness puts one wrapper per program on yapd's PATH, so the real daemon, D-Bus
interface, store, HTTP clients and output policy all run unchanged. Only the boundary programs
are replaced: PipeWire capture, the whisper.cpp and llama.cpp servers, Wayland typing and
clipboard tools, and Hyprland's focused-window query.

Each stand-in reads optional JSON control files from $YAP_E2E_FAKE_STATE and appends what it
received to JSONL logs there, so tests can script failures and assert on observable effects.
Nothing here prints request content to stdout or stderr, because yapd captures those streams
into its own logs and the privacy check requires them to stay free of dictated text.
"""
import json
import math
import os
import pathlib
import signal
import struct
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer

STATE = pathlib.Path(os.environ["YAP_E2E_FAKE_STATE"])
CLIPBOARD = STATE / "clipboard.txt"
SAMPLE_RATE = 16_000


def control(name, default):
    try:
        return json.loads((STATE / f"{name}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def record(name, entry):
    with (STATE / f"{name}.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def exit_when_parent_exits():
    """Stop a long-running stand-in if yapd goes away without killing it."""
    parent = os.getppid()

    def watch():
        while os.getppid() == parent:
            time.sleep(0.2)
        os._exit(0)

    threading.Thread(target=watch, daemon=True).start()


def write_pid(name):
    (STATE / f"{name}.pid").write_text(str(os.getpid()), encoding="utf-8")


# PipeWire capture ------------------------------------------------------------------------------


def pw_record(arguments):
    path = pathlib.Path(arguments[-1])
    mode = control("pw-record", {"mode": "speech"})["mode"]
    record("pw-record", {"arguments": arguments[:-1], "mode": mode})
    if mode == "exit-early":
        print("pw-record: no default source", file=sys.stderr)
        return 1

    # Exit straight from the handler: setting a threading.Event from a signal handler can
    # deadlock while the main thread is inside Event.wait(), so capture would never stop.
    signal.signal(signal.SIGINT, lambda *_: os._exit(0))
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    write_pid("pw-record")
    exit_when_parent_exits()
    frames = 0 if mode == "header-only" else SAMPLE_RATE // 2
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(SAMPLE_RATE)
        audio.writeframes(
            b"".join(
                struct.pack("<h", int(6000 * math.sin(2 * math.pi * 220 * index / SAMPLE_RATE)))
                for index in range(frames)
            )
        )

    while True:
        time.sleep(0.05)


# Local model servers ---------------------------------------------------------------------------


def read_body(handler):
    if handler.headers.get("Transfer-Encoding", "").lower() == "chunked":
        body = bytearray()
        while True:
            size = int(handler.rfile.readline().split(b";")[0].strip(), 16)
            if size == 0:
                handler.rfile.readline()
                return bytes(body)
            body += handler.rfile.read(size)
            handler.rfile.readline()
    return handler.rfile.read(int(handler.headers.get("Content-Length", "0")))


class QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200, {"status": "ok"})


class WhisperHandler(QuietHandler):
    def do_POST(self):
        body = read_body(self)
        if self.path != "/inference":
            self.reply(404, {"error": "not found"})
            return
        audio_start = body.find(b"RIFF")
        record(
            "whisper-requests",
            {
                "content_type": self.headers.get("Content-Type", "").split(";")[0],
                "has_wav": audio_start >= 0 and body[audio_start + 8 : audio_start + 12] == b"WAVE",
                "body_bytes": len(body),
            },
        )
        script = control("whisper", {"status": 200, "text": ""})
        if script["status"] != 200:
            self.reply(script["status"], {"error": "scripted failure"})
        else:
            self.reply(200, {"text": script["text"]})


class LanguageHandler(QuietHandler):
    def do_POST(self):
        body = read_body(self)
        if self.path != "/v1/chat/completions":
            self.reply(404, {"error": "not found"})
            return
        request = json.loads(body)
        record("llama-requests", {"messages": request.get("messages", [])})
        script = control("llama", {"status": 200, "content": ""})
        if script["status"] != 200:
            self.reply(script["status"], {"error": "scripted failure"})
        else:
            self.reply(200, {"choices": [{"message": {"role": "assistant", "content": script["content"]}}]})


def model_server(name, handler, arguments):
    port = int(arguments[arguments.index("--port") + 1])
    host = arguments[arguments.index("--host") + 1]
    model = pathlib.Path(arguments[arguments.index("--model") + 1])
    record(f"{name}-launches", {"arguments": arguments, "model_exists": model.is_file()})
    write_pid(name)
    exit_when_parent_exits()
    server = HTTPServer((host, port), handler)
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    server.serve_forever()
    return 0


# Wayland and Hyprland tools --------------------------------------------------------------------


def wtype(arguments):
    script = control("wtype", {"type": "ok", "paste": "ok"})
    if arguments == ["-d", "1", "-"]:
        text = sys.stdin.buffer.read().decode("utf-8")
        if script["type"] != "ok":
            return 1
        record("insertions", {"method": "type", "text": text})
        return 0
    if arguments == ["-M", "ctrl", "c", "-m", "ctrl"]:
        selection = control("selection", None)
        if selection is not None:
            CLIPBOARD.write_text(selection, encoding="utf-8")
        record("wtype-shortcuts", {"keys": "ctrl+c"})
        return 0
    if arguments == ["-M", "ctrl", "v", "-m", "ctrl"]:
        record("wtype-shortcuts", {"keys": "ctrl+v"})
        if script["paste"] != "ok":
            return 1
        text = CLIPBOARD.read_text(encoding="utf-8") if CLIPBOARD.exists() else ""
        record("insertions", {"method": "paste", "text": text})
        return 0
    print(f"wtype stand-in: unexpected arguments {arguments}", file=sys.stderr)
    return 2


def wl_copy(arguments):
    if arguments == ["--clear"]:
        CLIPBOARD.unlink(missing_ok=True)
        return 0
    CLIPBOARD.write_bytes(sys.stdin.buffer.read())
    return 0


def wl_paste(_arguments):
    if not CLIPBOARD.exists():
        print("No selection", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(CLIPBOARD.read_bytes())
    return 0


def hyprctl(arguments):
    if arguments != ["activewindow", "-j"]:
        return 2
    print(json.dumps({"class": control("hyprctl", {"class": "code"})["class"]}))
    return 0


PROGRAMS = {
    "pw-record": pw_record,
    "whisper-server": lambda arguments: model_server("whisper-server", WhisperHandler, arguments),
    "llama-server": lambda arguments: model_server("llama-server", LanguageHandler, arguments),
    "wtype": wtype,
    "wl-copy": wl_copy,
    "wl-paste": wl_paste,
    "hyprctl": hyprctl,
}

if __name__ == "__main__":
    sys.exit(PROGRAMS[sys.argv[1]](sys.argv[2:]))
