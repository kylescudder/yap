# Yap for Linux

The Linux port is a native Arch/Hyprland implementation beside the Swift/AppKit app. The user guide
is in the repository [README](../README.md); this document records the durable module boundaries.

`yap-core` owns the session machine: hold/release behavior, quick-tap cancellation, double-tap
locking, Command Mode, timer generations, and ignored edges. It contains no PipeWire, D-Bus, GTK,
filesystem, compositor, or model process code.

`yap-linux-daemon` owns one user's runtime truth. Its adapters capture private 16 kHz mono audio,
publish numeric RMS levels, transcribe through a persistent loopback whisper.cpp server, clean or
transform through a persistent loopback llama.cpp server, apply deterministic polishing and
snippets, insert through Wayland, and remove audio. Focused-app collection retains only a sanitized
application class; Command Mode selection stays in memory and the clipboard is restored.

The daemon also owns the private atomic XDG store for settings, snippets, and the newest 200
successful dictations. D-Bus exposes typed session state and JSON snapshots to thin clients;
hotkey timing and pipeline policy are never reimplemented in GTK or shell code.

`yap` provides offline diagnostics, explicit model installation/repair, dashboard launch, and
Hyprland service setup. `yapctl` sends user-owned compositor press/release edges. `yap-overlay` is a
non-focus-stealing layer-shell surface, `yap-ui` is the GTK4 dashboard, and `yap-tray` is the
StatusNotifier menu adapter.

`packaging/arch/PKGBUILD.dev` builds the checkout for pre-release hardware validation. The
production `PKGBUILD` consumes an immutable checksummed GitHub archive, keeps CUDA optional, and
installs all three user services. The disposable feasibility probe remains under `Prototypes/` and
is not packaged.

## Tests

`cargo test --locked --workspace --manifest-path Linux/Cargo.toml` runs the unit tests for the
session machine, store, output policy, and process adapters.

The end-to-end suite drives the built daemon:

```sh
cargo build --locked --bins --manifest-path Linux/Cargo.toml
dbus-run-session -- python3 Linux/e2e/run.py
```

Each test starts the real `yapd` on a private session bus with throwaway XDG directories and sends
hotkey edges through the real `yapctl`. The daemon's `PATH` contains only the stand-ins in
`e2e/fake_tool.py`, which replace the external programs it launches: `pw-record`, the
`whisper-server` and `llama-server` loopback servers, `wtype`, `wl-copy`/`wl-paste`, and `hyprctl`.
The journeys cover hold, quick-tap cancel, hands-free, and Command Mode dictation, plus cleanup,
snippet expansion, insertion and its clipboard fallback, history persistence, and capture,
model, transcription, and insertion failures. No microphone, model, compositor, or real clipboard
is used, so real speech recognition, language-model quality, and insertion into real applications
remain manual release checks (see [PARITY.md](PARITY.md)).

The model servers use fixed loopback ports 19401 and 19402. Stop a running daemon
(`systemctl --user stop yap.service`) before running the suite locally; the tests fail with that
message if the ports are busy.

`run.py` fails if any test fails, is skipped, or if fewer tests ran than its `MINIMUM_TESTS`
floor. `e2e/test_guard.py hygiene` rejects committed ignored, skipped, or placeholder tests and
end-to-end tests outside a `*_journey.py` file. `e2e/test_guard.py cargo-count` enforces a floor on
passing Rust tests and fails unless every `#[test]` under `crates/` ran, so a new test is checked
without editing the floor. Raise the floors occasionally to the current counts. Pull requests run all of this in the **E2E tests** job and upload per-test daemon and
stand-in logs.
