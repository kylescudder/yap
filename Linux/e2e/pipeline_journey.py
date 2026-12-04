#!/usr/bin/env python3
"""End-to-end dictation journeys through the built daemon.

Hotkey edges go through the real `yapctl`, and yapd runs its real capture, transcription, cleanup,
output policy, insertion and history code. Only the external programs it launches are stand-ins
(see `fake_tool.py`), so these tests do not verify real speech recognition, language-model
quality, PipeWire capture or Wayland insertion into real applications.

Run through `run.py` inside `dbus-run-session` after `cargo build --locked --bins`.
"""
import time
import unittest

from harness import DaemonTestCase


class DictationJourney(DaemonTestCase):
    def setUp(self):
        super().setUp()
        self.start_daemon()

    def private_logs(self):
        logs = [self.daemon_output()]
        logs += [path.read_text(encoding="utf-8", errors="replace") for path in self.runtime_dir.glob("*.log")]
        return "\n".join(logs)

    def test_held_dictation_is_cleaned_expanded_inserted_and_recorded(self):
        self.save_snippet("my address", "1 Example Street")
        self.script("whisper", {"status": 200, "text": "send the report to my address thank you"})
        self.script("llama", {"status": 200, "content": "Here is the cleaned text: Send the report to my address. Thank you."})

        session = self.dictate()

        self.assertEqual(session["last_error"], "")
        expected = "Send the report to 1 Example Street."
        self.assertEqual(self.records("insertions"), [{"method": "type", "text": expected}])

        [upload] = self.records("whisper-requests")
        self.assertEqual(upload["content_type"], "multipart/form-data")
        self.assertTrue(upload["has_wav"], "the captured WAV must be uploaded to the speech server")
        [cleanup] = self.records("llama-requests")
        self.assertIn("send the report to my address thank you", cleanup["messages"][-1]["content"])

        [entry] = self.data()["history"]
        self.assertEqual((entry["text"], entry["app_name"]), (expected, "code"))
        self.assert_no_captured_audio()

        logs = self.private_logs()
        self.assertNotIn("send the report", logs.lower(), "dictated text must stay out of logs")
        self.assertNotIn("Example Street", logs)

    def test_history_survives_restart_and_clearing_it_keeps_snippets(self):
        self.update_settings(cleanup_intensity="off")
        self.save_snippet("sign off", "Cheers")
        for text in ("First note.", "Second note."):
            self.script("whisper", {"status": 200, "text": text})
            self.assertEqual(self.dictate()["last_error"], "")
        self.assertEqual([entry["text"] for entry in self.data()["history"]], ["Second note.", "First note."])

        self.stop_daemon()
        self.start_daemon()
        self.assertEqual([entry["text"] for entry in self.data()["history"]], ["Second note.", "First note."])

        cleared = self.call("ClearHistory")
        self.assertIn('"history":[]', cleared[0])
        self.stop_daemon()
        self.start_daemon()
        restored = self.data()
        self.assertEqual(restored["history"], [])
        self.assertEqual([s["trigger"] for s in restored["snippets"]], ["sign off"])
        self.assert_private(self.state_file)

    def test_quick_tap_discards_the_recording_without_transcribing(self):
        self.script("whisper", {"status": 200, "text": "Should never be transcribed."})
        self.assertEqual(self.yapctl("press", "dictation"), "recording")
        self.assertEqual(self.yapctl("release", "dictation"), "awaiting-second-tap")

        self.assertEqual(self.wait_until_idle()["last_error"], "")
        self.assertEqual(len(self.records("pw-record")), 1)
        self.assertEqual(self.records("whisper-requests"), [])
        self.assertEqual(self.inserted(), [])
        self.assertEqual(self.data()["history"], [])
        self.assert_no_captured_audio()

    def test_cancel_aborts_a_held_recording(self):
        self.script("whisper", {"status": 200, "text": "Should never be transcribed."})
        self.assertEqual(self.yapctl("press", "dictation"), "recording")
        time.sleep(0.2)
        self.assertEqual(self.yapctl("cancel"), "idle")

        self.assertEqual(self.session()["phase"], "idle")
        self.assertEqual(self.records("whisper-requests"), [])
        self.assertEqual(self.inserted(), [])
        self.assert_no_captured_audio()

    def test_double_tap_records_hands_free_until_the_next_press(self):
        self.update_settings(cleanup_intensity="off")
        self.script("whisper", {"status": 200, "text": "Hands free works."})

        self.assertEqual(self.yapctl("press", "dictation"), "recording")
        self.assertEqual(self.yapctl("release", "dictation"), "awaiting-second-tap")
        self.assertEqual(self.yapctl("press", "dictation"), "recording-locked")
        self.assertEqual(self.yapctl("release", "dictation"), "recording-locked")
        time.sleep(0.7)  # past the quick-tap and double-tap windows
        self.assertEqual(self.session(), {"phase": "recording-locked", "action": "dictation", "locked": True, "last_error": ""})

        self.assertEqual(self.yapctl("press", "dictation"), "processing")
        self.yapctl("release", "dictation")
        self.assertEqual(self.wait_until_idle()["last_error"], "")
        self.assertEqual(self.inserted(), ["Hands free works."])

    def test_command_mode_rewrites_the_selection_and_restores_the_clipboard(self):
        self.set_clipboard("prior clipboard")
        self.script("selection", "teh quick draft")
        self.script("whisper", {"status": 200, "text": "fix the spelling"})
        self.script("llama", {"status": 200, "content": "Here is the corrected text: The quick draft."})

        self.assertEqual(self.yapctl("press", "command"), "recording")
        self.assertEqual(self.yapctl("release", "command"), "processing")
        self.assertEqual(self.wait_until_idle()["last_error"], "")

        self.assertEqual(self.records("insertions"), [{"method": "type", "text": "The quick draft."}])
        [request] = self.records("llama-requests")
        self.assertIn("fix the spelling", request["messages"][-1]["content"])
        self.assertIn("teh quick draft", request["messages"][-1]["content"])
        self.assertEqual(self.clipboard(), "prior clipboard")
        self.assertEqual(self.data()["history"], [], "Command Mode output is not dictation history")
        self.assert_no_captured_audio()

    def test_microphone_failure_is_reported_and_the_next_dictation_succeeds(self):
        self.update_settings(cleanup_intensity="off")
        self.script("pw-record", {"mode": "exit-early"})

        error = self.yapctl("press", "dictation", ok=False)
        self.assertIn("pw-record exited before capture began", error)
        session = self.session()
        self.assertEqual(session["phase"], "idle")
        self.assertIn("pw-record exited before capture began", session["last_error"])
        self.assert_no_captured_audio()

        self.script("pw-record", {"mode": "speech"})
        self.script("whisper", {"status": 200, "text": "Microphone is back."})
        self.assertEqual(self.dictate()["last_error"], "")
        self.assertEqual(self.inserted(), ["Microphone is back."])

    def test_a_capture_without_audio_is_rejected_before_transcription(self):
        self.script("pw-record", {"mode": "header-only"})

        self.assertIn("no usable audio", self.dictate()["last_error"])
        self.assertEqual(self.records("whisper-requests"), [])
        self.assertEqual(self.inserted(), [])
        self.assert_no_captured_audio()

    def test_transcription_failure_is_reported_and_a_retry_succeeds(self):
        self.update_settings(cleanup_intensity="off")
        self.script("whisper", {"status": 500})

        self.assertIn("rejected audio", self.dictate()["last_error"])
        self.assertEqual(self.inserted(), [])
        self.assertEqual(self.data()["history"], [])
        self.assert_no_captured_audio()

        self.script("whisper", {"status": 200, "text": "Second try worked."})
        self.assertEqual(self.dictate()["last_error"], "")
        self.assertEqual(self.inserted(), ["Second try worked."])
        self.assertEqual([entry["text"] for entry in self.data()["history"]], ["Second try worked."])

    def test_cleanup_off_inserts_multiline_unicode_verbatim(self):
        self.update_settings(cleanup_intensity="off", trim_courtesy=False)
        text = "Café — naïve résumé\nSecond line: 東京"
        self.script("whisper", {"status": 200, "text": text})

        self.assertEqual(self.dictate()["last_error"], "")
        self.assertEqual(self.inserted(), [text])
        self.assertEqual(self.records("llama-requests"), [], "cleanup off must not call the language model")

    def test_typing_failure_falls_back_to_paste_and_restores_the_clipboard(self):
        self.update_settings(cleanup_intensity="off")
        self.set_clipboard("prior clipboard")
        self.script("wtype", {"type": "fail", "paste": "ok"})
        self.script("whisper", {"status": 200, "text": "Pasted instead."})

        self.assertEqual(self.dictate()["last_error"], "")
        self.assertEqual(self.records("insertions"), [{"method": "paste", "text": "Pasted instead."}])
        self.assertEqual(self.clipboard(), "prior clipboard")
        self.assertEqual([entry["text"] for entry in self.data()["history"]], ["Pasted instead."])

    def test_insertion_failure_is_reported_and_not_recorded_in_history(self):
        self.update_settings(cleanup_intensity="off")
        self.set_clipboard("prior clipboard")
        self.script("wtype", {"type": "fail", "paste": "fail"})
        self.script("whisper", {"status": 200, "text": "Nowhere to go."})

        last_error = self.dictate()["last_error"]
        self.assertIn("direct text insertion failed", last_error)
        self.assertIn("clipboard insertion also failed", last_error)
        self.assertEqual(self.inserted(), [])
        self.assertEqual(self.data()["history"], [])
        self.assertEqual(self.clipboard(), "prior clipboard")

    def test_an_empty_transcript_inserts_nothing(self):
        self.script("whisper", {"status": 200, "text": "   "})

        self.assertEqual(self.dictate()["last_error"], "")
        self.assertEqual(len(self.records("whisper-requests")), 1)
        self.assertEqual(self.records("llama-requests"), [])
        self.assertEqual(self.inserted(), [])
        self.assertEqual(self.data()["history"], [])


class MissingSpeechModelJourney(DaemonTestCase):
    install_speech_model = False

    def test_dictation_reports_the_missing_model_and_inserts_nothing(self):
        self.start_daemon()
        last_error = self.dictate()["last_error"]

        self.assertIn("speech model is not installed", last_error)
        self.assertIn("yap model install", last_error)
        self.assertEqual(self.records("whisper-server-launches"), [])
        self.assertEqual(self.inserted(), [])
        self.assertEqual(self.data()["history"], [])
        self.assert_no_captured_audio()


class MissingLanguageModelJourney(DaemonTestCase):
    install_language_model = False

    def test_dictation_falls_back_to_deterministic_polish(self):
        self.start_daemon()
        self.save_snippet("my address", "1 Example Street")
        self.script("whisper", {"status": 200, "text": "Send the report to my address. Thank you."})

        self.assertEqual(self.dictate()["last_error"], "")
        self.assertEqual(self.inserted(), ["Send the report to 1 Example Street."])
        self.assertEqual(self.records("llama-server-launches"), [])
        self.assertIn("deterministic fallback", self.daemon_output())


if __name__ == "__main__":
    unittest.main()
