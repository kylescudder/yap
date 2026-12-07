#!/usr/bin/env python3
"""End-to-end checks of the built daemon's settings, snippets and state handling over D-Bus.

Run through `run.py` inside `dbus-run-session` after `cargo build --locked --bins`.
"""
import json
import subprocess
import time
import unittest

from harness import SERVICE, TARGET, DaemonTestCase


class DaemonJourney(DaemonTestCase):
    def setUp(self):
        super().setUp()
        self.start_daemon()

    def test_settings_and_snippets_persist_across_a_daemon_restart(self):
        self.assertIn("phase: idle", self.yapctl("status"))
        self.assertEqual(self.yapctl("cancel").lower(), "idle")

        initial = self.data()
        self.assertEqual(initial["settings"]["cleanup_intensity"], "medium")
        self.assertEqual(initial["snippets"], [])

        settings = {"cleanup_intensity": "high", "audio_mode": "lower", "duck_level": 0.3, "trim_courtesy": False}
        updated = json.loads(self.call("UpdateSettings", "s", json.dumps(settings))[0])
        self.assertEqual(updated["settings"], settings)
        # Each change is committed to disk before it is acknowledged, not only by a later write.
        self.assertEqual(json.loads(self.state_file.read_text())["settings"], settings)
        error = self.call("UpdateSettings", "s", json.dumps({**settings, "duck_level": 2}), ok=False)
        self.assertIn("duck_level", error)
        self.assertEqual(json.loads(self.state_file.read_text())["settings"], settings)

        self.save_snippet("my address", "1 Example Street")
        saved = self.save_snippet("sign off", "Cheers, Kyle")
        self.assertEqual([s["trigger"] for s in saved["snippets"]], ["my address", "sign off"])
        address = next(s for s in saved["snippets"] if s["trigger"] == "my address")
        after_remove = json.loads(self.call("RemoveSnippet", "t", address["id"])[0])
        self.assertEqual([s["trigger"] for s in after_remove["snippets"]], ["sign off"])

        self.assert_private(self.state_file)
        self.stop_daemon()
        self.start_daemon()

        restored = self.data()
        self.assertEqual(restored["settings"], settings)
        self.assertEqual([(s["trigger"], s["expansion"]) for s in restored["snippets"]], [("sign off", "Cheers, Kyle")])

    def test_snippet_edits_are_validated_and_rejections_change_nothing(self):
        saved = self.save_snippet("sign off", "Cheers")
        snippet_id = saved["snippets"][0]["id"]

        self.assertIn("must not be empty", self.call("SaveSnippet", "tss", 0, "   ", "text", ok=False))
        self.assertIn("must not be empty", self.call("SaveSnippet", "tss", 0, "trigger", "", ok=False))
        self.assertIn("unknown snippet id", self.call("SaveSnippet", "tss", snippet_id + 100, "x", "y", ok=False))
        self.assertIn("unknown snippet id", self.call("RemoveSnippet", "t", snippet_id + 100, ok=False))

        edited = json.loads(self.call("SaveSnippet", "tss", snippet_id, "  sign off  ", "  Best wishes  ")[0])
        self.assertEqual(
            [(s["id"], s["trigger"], s["expansion"]) for s in edited["snippets"]],
            [(snippet_id, "sign off", "Best wishes")],
        )
        self.assertEqual(self.data()["snippets"], edited["snippets"])

    def test_unknown_hotkey_actions_are_rejected_without_changing_state(self):
        error = self.call("Edge", "sb", "shout", "true", ok=False)
        self.assertIn("unknown action", error)
        self.assertEqual(self.session(), {"phase": "idle", "action": "", "locked": False, "last_error": ""})
        self.assertEqual(self.records("pw-record"), [], "a rejected edge must not open the microphone")


class CorruptStateJourney(DaemonTestCase):
    def test_daemon_refuses_to_start_on_corrupt_state_and_leaves_it_untouched(self):
        self.state_file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        corrupt = b'{"version":1,"settings":'
        self.state_file.write_bytes(corrupt)
        self.state_file.chmod(0o600)

        log = self.daemon_log.open("w", encoding="utf-8")
        daemon = subprocess.Popen([str(TARGET / "yapd")], env=self.env, stdout=log, stderr=subprocess.STDOUT)
        log.close()
        try:
            returncode = daemon.wait(timeout=15)
        finally:
            if daemon.poll() is None:
                daemon.kill()
                daemon.wait()

        self.assertNotEqual(returncode, 0, "yapd must not run on top of unreadable state")
        time.sleep(0.2)
        self.assertNotEqual(
            subprocess.run(["busctl", "--user", "status", SERVICE], capture_output=True).returncode,
            0,
            "yapd must not claim the bus name with unreadable state",
        )
        self.assertEqual(self.state_file.read_bytes(), corrupt, "yapd must never overwrite unreadable state")


if __name__ == "__main__":
    unittest.main()
