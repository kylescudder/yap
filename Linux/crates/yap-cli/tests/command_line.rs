use std::process::{Command, Output};

fn run(binary: &str, args: &[&str]) -> Output {
    Command::new(binary)
        .args(args)
        .env(
            "DBUS_SESSION_BUS_ADDRESS",
            "unix:path=/nonexistent-yap-test-bus",
        )
        .env("NO_COLOR", "1")
        .output()
        .expect("CLI must launch")
}

#[test]
fn help_is_available_without_a_session_bus() {
    for (binary, commands) in [
        (
            env!("CARGO_BIN_EXE_yap"),
            &["gui", "doctor", "model", "setup"][..],
        ),
        (
            env!("CARGO_BIN_EXE_yapctl"),
            &["press", "release", "status", "cancel"][..],
        ),
    ] {
        let output = run(binary, &["--help"]);
        assert!(output.status.success(), "{output:?}");
        let help = String::from_utf8(output.stdout).unwrap();
        for command in commands {
            assert!(help.contains(command), "missing {command}: {help}");
        }
        assert!(output.stderr.is_empty());
    }
}

#[test]
fn nested_help_explains_model_installation_and_hotkey_actions() {
    for (binary, args, expected) in [
        (
            env!("CARGO_BIN_EXE_yap"),
            vec!["model", "--help"],
            "install",
        ),
        (
            env!("CARGO_BIN_EXE_yap"),
            vec!["setup", "--help"],
            "hyprland",
        ),
        (
            env!("CARGO_BIN_EXE_yap"),
            vec!["doctor", "--help"],
            "--json",
        ),
        (
            env!("CARGO_BIN_EXE_yapctl"),
            vec!["press", "--help"],
            "dictation",
        ),
        (
            env!("CARGO_BIN_EXE_yapctl"),
            vec!["release", "--help"],
            "command",
        ),
    ] {
        let output = run(binary, &args);
        assert!(output.status.success(), "{output:?}");
        assert!(String::from_utf8(output.stdout).unwrap().contains(expected));
        assert!(output.stderr.is_empty());
    }
}

#[test]
fn version_is_available_without_a_session_bus() {
    for (binary, name) in [
        (env!("CARGO_BIN_EXE_yap"), "yap"),
        (env!("CARGO_BIN_EXE_yapctl"), "yapctl"),
    ] {
        let output = run(binary, &["--version"]);
        assert!(output.status.success(), "{output:?}");
        assert_eq!(
            String::from_utf8(output.stdout).unwrap().trim(),
            format!("{name} {}", env!("CARGO_PKG_VERSION"))
        );
        assert!(output.stderr.is_empty());
    }
}

#[test]
fn missing_and_unknown_commands_are_usage_errors() {
    for binary in [env!("CARGO_BIN_EXE_yap"), env!("CARGO_BIN_EXE_yapctl")] {
        for args in [vec![], vec!["unknown-command"], vec!["--unknown-option"]] {
            let output = run(binary, &args);
            assert_eq!(output.status.code(), Some(2), "{output:?}");
            assert!(output.stdout.is_empty());
            let error = String::from_utf8(output.stderr).unwrap();
            assert!(error.contains("Usage:"), "{error}");
            assert!(!error.contains("session bus"), "{error}");
        }
    }
}

#[test]
fn hotkey_edges_require_a_valid_action_before_connecting() {
    for edge in ["press", "release"] {
        for args in [
            vec![edge],
            vec![edge, "invalid-action"],
            vec![edge, "dictation", "extra"],
        ] {
            let output = run(env!("CARGO_BIN_EXE_yapctl"), &args);
            assert_eq!(output.status.code(), Some(2), "{output:?}");
            let error = String::from_utf8(output.stderr).unwrap();
            assert!(error.contains("error:"), "{error}");
            assert!(!error.contains("session bus"), "{error}");
        }
    }
}

#[test]
fn valid_hotkey_edges_reach_the_session_bus() {
    for edge in ["press", "release"] {
        for action in ["dictation", "command"] {
            let output = run(env!("CARGO_BIN_EXE_yapctl"), &[edge, action]);
            assert_eq!(output.status.code(), Some(1), "{output:?}");
            assert!(
                String::from_utf8(output.stderr)
                    .unwrap()
                    .contains("could not connect to the session bus")
            );
        }
    }
}
