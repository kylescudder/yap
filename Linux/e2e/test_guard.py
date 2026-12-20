#!/usr/bin/env python3
"""Guards against silently lost Linux test coverage.

    python3 Linux/e2e/test_guard.py hygiene
        Fails if committed tests are ignored, skipped or left as placeholders, or if an end-to-end
        test sits in a file that run.py does not discover.

    python3 Linux/e2e/test_guard.py cargo-count --minimum N cargo-test.log
        Fails unless the saved `cargo test` output reports at least N passed tests, with none
        failed, ignored or filtered out, and unless every `#[test]` in the crates actually ran.
"""
import argparse
import pathlib
import re
import sys

LINUX = pathlib.Path(__file__).resolve().parents[1]

FORBIDDEN = {
    "crates": (
        "*.rs",
        re.compile(r"#\[ignore|\btodo!\s*\(|\bunimplemented!\s*\("),
    ),
    "e2e": (
        "*.py",
        re.compile(r"\bskipTest\b|unittest\.skip|\bskipIf\b|\bskipUnless\b|\bexpectedFailure\b"),
    ),
}

RUST_TEST = re.compile(r"^\s*#\[(?:tokio::)?test(?:\(.*\))?\]", re.MULTILINE)
PYTHON_TEST = re.compile(r"^\s*def test\w*\(", re.MULTILINE)
SECTION = re.compile(r"^\s*(?P<kind>Running|Doc-tests) ", re.MULTILINE)

RESULT = re.compile(
    r"^test result: (?P<status>\w+)\. (?P<passed>\d+) passed; (?P<failed>\d+) failed; "
    r"(?P<ignored>\d+) ignored; \d+ measured; (?P<filtered>\d+) filtered out",
    re.MULTILINE,
)


def hygiene():
    this_file = pathlib.Path(__file__).resolve()
    offences = []
    for folder, (pattern, forbidden) in FORBIDDEN.items():
        for path in sorted((LINUX / folder).rglob(pattern)):
            if path.resolve() == this_file or "target" in path.parts:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if forbidden.search(line):
                    offences.append(f"{path.relative_to(LINUX)}:{number}: {line.strip()}")
    for path in sorted((LINUX / "e2e").rglob("*.py")):
        if not path.name.endswith("_journey.py") and PYTHON_TEST.search(path.read_text(encoding="utf-8")):
            offences.append(f"{path.relative_to(LINUX)}: defines tests but run.py only discovers *_journey.py")
    for offence in offences:
        print(f"skipped, placeholder or undiscovered test: {offence}", file=sys.stderr)
    if not offences:
        print("test hygiene: no ignored, skipped, placeholder or undiscovered tests")
    return 1 if offences else 0


def source_test_count():
    return sum(
        len(RUST_TEST.findall(path.read_text(encoding="utf-8")))
        for path in (LINUX / "crates").rglob("*.rs")
        if "target" not in path.parts
    )


def cargo_count(minimum, log):
    output = pathlib.Path(log).read_text(encoding="utf-8", errors="replace")
    sections = [(match.start(), match["kind"]) for match in SECTION.finditer(output)]
    results = []
    for match in RESULT.finditer(output):
        kinds = [kind for start, kind in sections if start < match.start()]
        results.append({**match.groupdict(), "doc": bool(kinds) and kinds[-1] == "Doc-tests"})
    totals = {key: sum(int(result[key]) for result in results) for key in ("passed", "failed", "ignored", "filtered")}
    ran = sum(int(result["passed"]) for result in results if not result["doc"])
    declared = source_test_count()
    print(
        f"cargo test: {totals['passed']} passed, {totals['failed']} failed, {totals['ignored']} ignored; "
        f"{ran} of {declared} #[test] functions in the crates ran"
    )
    problems = []
    if not results:
        problems.append("no `test result:` lines found")
    if any(result["status"] != "ok" for result in results) or totals["failed"]:
        problems.append(f"{totals['failed']} tests failed")
    if totals["ignored"]:
        problems.append(f"{totals['ignored']} tests were ignored")
    if totals["filtered"]:
        problems.append(f"{totals['filtered']} tests were filtered out")
    if ran != declared:
        problems.append(
            f"{declared} #[test] functions are declared but {ran} ran; a test is outside the module tree, "
            "behind a cfg that CI does not enable, or the log is incomplete"
        )
    if totals["passed"] < minimum:
        problems.append(f"only {totals['passed']} tests passed; expected at least {minimum}")
    for problem in problems:
        print(f"cargo test coverage check failed: {problem}", file=sys.stderr)
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("hygiene")
    count = commands.add_parser("cargo-count")
    count.add_argument("--minimum", type=int, required=True)
    count.add_argument("log")
    arguments = parser.parse_args()
    if arguments.command == "hygiene":
        return hygiene()
    return cargo_count(arguments.minimum, arguments.log)


if __name__ == "__main__":
    sys.exit(main())
