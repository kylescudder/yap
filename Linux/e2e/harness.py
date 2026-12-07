"""Shared harness for end-to-end tests of the built Linux daemon.

Each test gets a private yapd on the private session bus from `dbus-run-session`, throwaway XDG
directories, and a PATH that contains only the stand-ins from `fake_tool.py`. The real yapd and
yapctl binaries, D-Bus interface, store, HTTP clients and output policy run unchanged. No real
state, model, microphone, compositor or clipboard is touched.
"""
import json
import os
import pathlib
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest

LINUX = pathlib.Path(__file__).resolve().parents[1]
TARGET = LINUX / "target" / "debug"
FAKE_TOOL = pathlib.Path(__file__).with_name("fake_tool.py")
FAKE_PROGRAMS = ("pw-record", "whisper-server", "llama-server", "wtype", "wl-copy", "wl-paste", "hyprctl")
LONG_RUNNING_FAKES = ("pw-record", "whisper-server", "llama-server")

SERVICE = "com.yap.Yap"
OBJECT_PATH = "/com/yap/Yap/Dictation"
INTERFACE = "com.yap.Yap.Dictation1"

# yapd binds its local model servers to these fixed loopback ports (runtime.rs).
MODEL_PORTS = (19401, 19402)

# Content-addressed model locations from model.rs. yapd only checks that these files exist before
# launching the model servers; if the pins change, tests fail with yapd's "expected <path>" error.
SPEECH_MODEL = (
    "large-v3-turbo-q5_0",
    "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
    "ggml-large-v3-turbo-q5_0.bin",
)
LANGUAGE_MODEL = (
    "qwen3-4b-q4_k_m",
    "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
    "Qwen3-4B-Q4_K_M.gguf",
)

HOLD_SECONDS = 0.5  # longer than yap-core's 350 ms hold threshold


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


class DaemonTestCase(unittest.TestCase):
    """Base class: provisions an isolated environment; tests call `start_daemon()`."""

    install_speech_model = True
    install_language_model = True

    def setUp(self):
        if "DBUS_SESSION_BUS_ADDRESS" not in os.environ:
            self.fail("run under dbus-run-session so yapd gets a private session bus")
        busy = [port for port in MODEL_PORTS if port_in_use(port)]
        if busy:
            self.fail(
                f"loopback ports {busy} are in use; stop any running Yap daemon "
                "(systemctl --user stop yap.service) before running the end-to-end tests"
            )
        for binary in ("yapd", "yapctl"):
            if not (TARGET / binary).is_file():
                self.fail(f"{TARGET / binary} is missing; run cargo build --locked --bins first")

        tmp = tempfile.TemporaryDirectory(prefix="yap-e2e-")
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(tmp.name)
        runtime = self.base / "runtime"
        runtime.mkdir(mode=0o700)
        self.runtime_dir = runtime / "yap"
        self.data_home = self.base / "data"
        self.state_file = self.data_home / "yap" / "state.json"
        self.fake_state = self.base / "fakes"
        self.fake_state.mkdir()
        self.daemon_log = self.base / "yapd.log"

        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        for program in FAKE_PROGRAMS:
            wrapper = bin_dir / program
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_TOOL}" {program} "$@"\n')
            wrapper.chmod(0o755)

        self.env = {
            "HOME": str(self.base / "home"),
            "XDG_DATA_HOME": str(self.data_home),
            "XDG_CONFIG_HOME": str(self.base / "config"),
            "XDG_CACHE_HOME": str(self.base / "cache"),
            "XDG_RUNTIME_DIR": str(runtime),
            "DBUS_SESSION_BUS_ADDRESS": os.environ["DBUS_SESSION_BUS_ADDRESS"],
            # Only the stand-ins are reachable, so a developer machine's real wtype, wl-copy,
            # pw-record or model servers can never be driven by a test.
            "PATH": str(bin_dir),
            "YAP_E2E_FAKE_STATE": str(self.fake_state),
        }
        if self.install_speech_model:
            self.install_model(SPEECH_MODEL)
        if self.install_language_model:
            self.install_model(LANGUAGE_MODEL)

        self.daemon = None
        # Cleanups run last-in first-out: stop processes, then save logs, then delete the directory.
        self.addCleanup(self.save_artifacts)
        self.addCleanup(self.cleanup_processes)

    # Environment ------------------------------------------------------------------------------

    def install_model(self, spec):
        name, digest, file_name = spec
        path = self.data_home / "yap" / "models" / name / digest / file_name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"placeholder model for end-to-end tests")

    def script(self, name, value):
        (self.fake_state / f"{name}.json").write_text(json.dumps(value), encoding="utf-8")

    def records(self, name):
        path = self.fake_state / f"{name}.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def set_clipboard(self, text):
        (self.fake_state / "clipboard.txt").write_text(text, encoding="utf-8")

    def clipboard(self):
        path = self.fake_state / "clipboard.txt"
        return path.read_text(encoding="utf-8") if path.exists() else None

    def inserted(self):
        return [entry["text"] for entry in self.records("insertions")]

    # Daemon lifecycle --------------------------------------------------------------------------

    def start_daemon(self):
        log = self.daemon_log.open("a", encoding="utf-8")
        self.daemon = subprocess.Popen([str(TARGET / "yapd")], env=self.env, stdout=log, stderr=subprocess.STDOUT)
        log.close()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.daemon.poll() is not None:
                self.fail(f"yapd exited early with {self.daemon.returncode}:\n{self.daemon_output()}")
            if subprocess.run(["busctl", "--user", "status", SERVICE], capture_output=True).returncode == 0:
                return
            time.sleep(0.1)
        self.fail("yapd never claimed com.yap.Yap on the session bus")

    def stop_daemon(self):
        if self.daemon is None:
            return
        if self.daemon.poll() is None:
            self.daemon.send_signal(signal.SIGTERM)
            self.assertEqual(self.daemon.wait(timeout=10), 0, "yapd should exit cleanly on SIGTERM")
        self.daemon = None
        self.reap_fakes()

    def reap_fakes(self):
        """Ensures no stand-in outlives its daemon, so a restart can bind the model ports again."""
        for program in LONG_RUNNING_FAKES:
            pid_file = self.fake_state / f"{program}.pid"
            if not pid_file.exists():
                continue
            pid = int(pid_file.read_text())
            pid_file.unlink()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and process_alive(pid):
                time.sleep(0.05)
            if process_alive(pid):
                os.kill(pid, signal.SIGKILL)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(port_in_use(port) for port in MODEL_PORTS):
            time.sleep(0.05)

    def cleanup_processes(self):
        if self.daemon is not None and self.daemon.poll() is None:
            self.daemon.kill()
            self.daemon.wait(timeout=10)
        self.daemon = None
        self.reap_fakes()

    def daemon_output(self):
        return self.daemon_log.read_text(encoding="utf-8", errors="replace") if self.daemon_log.exists() else ""

    def save_artifacts(self):
        root = os.environ.get("YAP_E2E_ARTIFACTS")
        if not root:
            return
        destination = pathlib.Path(root) / self.id().split(".", 1)[-1]
        destination.mkdir(parents=True, exist_ok=True)
        for source in [self.daemon_log, *self.fake_state.glob("*.jsonl"), *self.runtime_dir.glob("*.log")]:
            if source.is_file():
                shutil.copy2(source, destination / source.name)

    # D-Bus and CLI -----------------------------------------------------------------------------

    def call(self, method, signature="", *args, ok=True):
        command = ["busctl", "--user", "--json=short", "call", SERVICE, OBJECT_PATH, INTERFACE, method]
        if signature:
            command += [signature, *map(str, args)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        if not ok:
            self.assertNotEqual(result.returncode, 0, f"{method} should be rejected")
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["data"]

    def data(self):
        return json.loads(self.call("Data")[0])

    def session(self):
        phase, action, locked, last_error = self.call("State")
        return {"phase": phase, "action": action, "locked": locked, "last_error": last_error}

    def yapctl(self, *args, ok=True):
        result = subprocess.run([str(TARGET / "yapctl"), *args], env=self.env, capture_output=True, text=True, timeout=15)
        if not ok:
            self.assertNotEqual(result.returncode, 0, f"yapctl {' '.join(args)} should fail")
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def update_settings(self, **changes):
        settings = {**self.data()["settings"], **changes}
        return json.loads(self.call("UpdateSettings", "s", json.dumps(settings))[0])

    def save_snippet(self, trigger, expansion):
        return json.loads(self.call("SaveSnippet", "tss", 0, trigger, expansion)[0])

    def wait_until_idle(self, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            session = self.session()
            if session["phase"] == "idle":
                return session
            time.sleep(0.05)
        self.fail(f"yapd did not return to idle; last state {self.session()}\n{self.daemon_output()}")

    def dictate(self):
        """Holds the Dictation binding past the hold threshold, then waits for the pipeline."""
        self.assertEqual(self.yapctl("press", "dictation"), "recording")
        time.sleep(HOLD_SECONDS)
        self.assertEqual(self.yapctl("release", "dictation"), "processing")
        return self.wait_until_idle()

    def assert_no_captured_audio(self):
        leftovers = sorted(path.name for path in self.runtime_dir.glob("*.wav"))
        self.assertEqual(leftovers, [], "captured audio must be removed after every outcome")

    def assert_private(self, path):
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


def process_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A zombie still answers signal 0; treat an exited child as gone.
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as status:
            return status.read().split(")")[-1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False  # exited between the signal check and reading its status
