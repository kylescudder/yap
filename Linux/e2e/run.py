#!/usr/bin/env python3
"""Runs every `*_journey.py` end-to-end test and fails on any lost or weakened coverage.

Usage, after `cargo build --locked --bins --manifest-path Linux/Cargo.toml`:

    dbus-run-session -- python3 Linux/e2e/run.py

The run fails when any test fails, errors, is skipped, is an expected failure or unexpectedly
passes, or when fewer than MINIMUM_TESTS ran, so a test cannot silently disappear. Raise the floor
when adding tests. Set YAP_E2E_ARTIFACTS to a directory to keep per-test daemon and stand-in logs
and a JSON summary.
"""
import json
import os
import pathlib
import sys
import unittest

MINIMUM_TESTS = 19
E2E = pathlib.Path(__file__).resolve().parent


def main():
    suite = unittest.defaultTestLoader.discover(str(E2E), pattern="*_journey.py", top_level_dir=str(E2E))
    result = unittest.TextTestRunner(verbosity=2).run(suite)

    problems = []
    if result.testsRun < MINIMUM_TESTS:
        problems.append(f"only {result.testsRun} tests ran; expected at least {MINIMUM_TESTS}")
    for label, entries in (
        ("failed", result.failures),
        ("errored", result.errors),
        ("skipped", result.skipped),
        ("expected failure", result.expectedFailures),
    ):
        problems += [f"{label}: {test.id()}" for test, _ in entries]
    problems += [f"unexpected success: {test.id()}" for test in result.unexpectedSuccesses]

    summary = {
        "ran": result.testsRun,
        "failed": len(result.failures) + len(result.errors),
        "skipped": len(result.skipped),
        "minimum": MINIMUM_TESTS,
        "problems": problems,
    }
    artifacts = os.environ.get("YAP_E2E_ARTIFACTS")
    if artifacts:
        pathlib.Path(artifacts).mkdir(parents=True, exist_ok=True)
        (pathlib.Path(artifacts) / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    print(f"\nE2E summary: {summary['ran']} ran, {summary['failed']} failed, {summary['skipped']} skipped")
    for problem in problems:
        print(f"E2E coverage check failed: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
