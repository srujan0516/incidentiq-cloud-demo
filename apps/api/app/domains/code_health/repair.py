"""Generate, test and optionally apply one local Python correction in a trusted repository.

The test workspace protects against accidental file edits, not malicious code.
Use only trusted projects and installed dependencies. No network service invokes this CLI.
"""

import argparse
import ast
import difflib
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from app.domains.code_health.scan import EXCLUDED, git, inspect_source
from app.domains.code_health.transforms import BUILDERS, plan_transform

TRIAL = Path(__file__).with_name("_trial.py").resolve()
REPAIR_RULES = tuple(BUILDERS)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local_path(root, relative):
    path = PurePosixPath(relative)
    if (
        not relative
        or path.is_absolute()
        or str(path) != relative
        or not path.parts
        or ".." in path.parts
        or ":" in relative
        or "\\" in relative
        or not relative.isprintable()
        or any(p.startswith(".") or p.endswith((" ", ".")) or p in EXCLUDED for p in path.parts)
    ):
        raise ValueError("Expected a repository-relative path without hidden or parent components")
    result = root / path
    if result.resolve() != result or not result.resolve().is_relative_to(root):
        raise ValueError("Linked files or directories are not supported")
    return result


def capture(root):
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    files = {}
    size = 0
    for name in sorted(set(paths)):
        if not name.endswith(".py") or any(
            p.startswith(".") or p in EXCLUDED for p in PurePosixPath(name).parts
        ):
            continue
        path = local_path(root, name)
        if not path.exists():
            continue
        if not path.is_file() or path.stat().st_size > 2_000_000 or len(files) >= 5000:
            raise ValueError("Unsupported source tree or file size")
        data = path.read_bytes()
        size += len(data)
        if size > 32_000_000:
            raise ValueError("Python workspace exceeds 32 MB")
        files[name] = data
    return files


def trial(files, tests, path, runner, timeout):
    with tempfile.TemporaryDirectory(prefix="incidentiq-trial-") as temp:
        work = Path(temp) / "workspace"
        for name, data in files.items():
            dest = work / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        output = Path(temp) / "outcome.json"
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "LANG", "LC_ALL", "PATHEXT"}
        }
        env.update(
            HOME=temp,
            USERPROFILE=temp,
            TEMP=temp,
            TMP=temp,
            TMPDIR=temp,
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        )
        try:
            process = subprocess.run(
                [sys.executable, "-I", "-B", str(TRIAL), runner, tests, path, str(output)],
                cwd=work,
                env=env,
                timeout=timeout,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Test deadline exceeded. Repair blocked.") from exc
        if process.returncode or not output.is_file() or output.stat().st_size > 8_000_000:
            raise ValueError(
                "Test collection or execution failed. Check dependencies and run the suite separately."
            )
        record = json.loads(output.read_text(encoding="utf8"))
        if not record["outcomes"] or "error" in record["outcomes"].values():
            raise ValueError("No usable test suite or a test raised an error")
        if any((work / name).read_bytes() != data for name, data in files.items()):
            raise ValueError("Tests changed a source file in the trial")
        return record


def target_lines(source, rule, line):
    if rule != "mutable_default":
        return {line}
    matches = [
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        and any(
            isinstance(v, ast.List | ast.Set | ast.Dict) and v.lineno == line
            for v in n.args.defaults + n.args.kw_defaults
        )
    ]
    if len(matches) != 1:
        raise ValueError("Unclear correction location")
    fn = matches[0]
    return set(range(fn.body[0].lineno, fn.end_lineno + 1))


def prove(files, candidate, path, tests, runner, timeout, lines, required_line):
    before = trial(files, tests, path, runner, timeout)
    failed = {test for test, outcome in before["outcomes"].items() if outcome == "fail"}
    if not failed or not all(lines.intersection(before["reached"][test]) for test in failed):
        raise ValueError(
            "Every failing regression test must exercise the finding before a fix can be applied"
        )
    # Repeat in a fresh directory so a one-off failure cannot authorize an edit.
    repeat = trial(files, tests, path, runner, timeout)
    if repeat["outcomes"] != before["outcomes"] or not all(
        lines.intersection(repeat["reached"][test]) for test in failed
    ):
        raise ValueError("Original failure did not reproduce consistently. Check for flaky tests.")
    expected = {k: ("skip" if v == "skip" else "pass") for k, v in before["outcomes"].items()}
    for _ in range(2):
        after = trial({**files, path: candidate}, tests, path, runner, timeout)
        if after["outcomes"] != expected:
            raise ValueError("Candidate failed, skipped or changed tests. No changes applied.")
        if not all(required_line in after["reached"].get(test, ()) for test in failed):
            raise ValueError("Formerly failing tests did not execute the corrected line")
    return {
        "repaired_tests": sorted(failed),
        "baseline_runs": 2,
        "corrected_line": required_line,
        "passed": list(expected.values()).count("pass"),
        "skipped": list(expected.values()).count("skip"),
        "successful_runs": 2,
    }


def state_folder(root):
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state")
    # A long local profile plus the project digest and receipt ID can exceed
    # Win32's path limit. Keep the full identifiers and the same backup location.
    if os.name == "nt":
        path = os.path.abspath(base)
        if not path.startswith("\\\\?\\"):
            if path.startswith("\\\\"):
                path = "UNC\\" + path[2:]
            base = Path("\\\\?\\" + path)
    return base / "IncidentIQ" / "repairs" / digest(os.fsencode(root))


@contextmanager
def locked(root):
    folder = state_folder(root)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    guard = folder / "applying.lock"
    try:
        guard.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("A local correction is already being applied") from exc
    try:
        yield folder
    finally:
        guard.unlink(missing_ok=True)


def replace_checked(target, expected, data):
    if not target.is_file() or target.resolve() != target or target.stat().st_nlink != 1:
        raise ValueError("Target changed or has multiple links")
    mode = stat.S_IMODE(target.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        staged = Path(temp.name)
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        staged.chmod(mode)
        if target.resolve() != target or digest(target.read_bytes()) != expected:
            raise ValueError("Target changed since review. Refusing to overwrite edits.")
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def rollback(root, receipt):
    if not re.fullmatch(r"[0-9a-f]{32}", receipt):
        raise ValueError("Use a local receipt ID")
    with locked(root) as folder:
        entry = folder / receipt
        info = json.loads((entry / "receipt.json").read_text(encoding="utf8"))
        original = (entry / "before").read_bytes()
        if digest(original) != info["before"] or (entry / "rolled-back").exists():
            raise ValueError("Backup damaged or already rolled back")
        target = local_path(root, info["path"])
        replace_checked(target, info["after"], original)
        (entry / "rolled-back").touch()
        return {"restored": info["path"], "receipt": receipt}


def repair(root, path, rule, line, tests, runner="unittest", timeout=60, apply=False, expect=None):
    root = root.resolve()
    target = local_path(root, path)
    test_dir = local_path(root, tests)
    if not path.endswith(".py") or not test_dir.is_dir() or target.is_relative_to(test_dir):
        raise ValueError("Select a Python module outside the test directory")
    if runner not in ("unittest", "pytest") or not 1 <= timeout <= 300:
        raise ValueError("Unsupported test runner or timeout")
    files = capture(root)
    if path not in files or len(files[path]) > 512000:
        raise ValueError("The target is unavailable, ignored or too large")
    original = files[path]
    source = original.decode("utf-8")
    if not any(f.rule == rule and f.line == line for f in inspect_source(target, source)):
        raise ValueError("Finding no longer present at the selected location")
    replacement, required_line = plan_transform(source, rule, line)
    candidate = replacement.encode("utf-8")
    if sum(f.rule == rule for f in inspect_source(target, replacement)) >= sum(
        f.rule == rule for f in inspect_source(target, source)
    ):
        raise ValueError("Finding was not removed")
    identity = {
        "path": path,
        "rule": rule,
        "line": line,
        "tests": tests,
        "runner": runner,
        "before": digest(original),
        "after": digest(candidate),
    }
    signature = json.dumps(
        [
            identity,
            [(k, digest(v)) for k, v in files.items()],
            str(root),
            sys.version,
            digest(TRIAL.read_bytes()),
            digest(Path(__file__).read_bytes()),
            required_line,
        ],
        sort_keys=True,
    ).encode()
    preview = digest(signature)
    if apply and expect != preview:
        raise ValueError("Missing or stale preview ID. Generate a new preview.")
    diff = "".join(
        difflib.unified_diff(
            source.splitlines(True),
            replacement.splitlines(True),
            fromfile="a/" + path,
            tofile="b/" + path,
        )
    )
    verified = prove(
        files,
        candidate,
        path,
        tests,
        runner,
        timeout,
        target_lines(source, rule, line),
        required_line,
    )
    output = {"preview_id": preview, "diff": diff, "verification": verified, "applied": False}
    if apply:
        with locked(root) as folder:
            if capture(root) != files:
                raise ValueError("The checkout changed while tests ran")
            receipt = uuid.uuid4().hex
            entry = folder / receipt
            entry.mkdir(mode=0o700)
            (entry / "before").write_bytes(original)
            (entry / "receipt.json").write_text(
                json.dumps({**identity, "verification": verified, "preview_id": preview}, indent=2),
                encoding="utf8",
            )
            replace_checked(target, identity["before"], candidate)
            output.update(applied=True, receipt=receipt)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--path")
    parser.add_argument("--tests")
    parser.add_argument("--runner", choices=("unittest", "pytest"), default="unittest")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--line", type=int)
    parser.add_argument("--rule", choices=REPAIR_RULES)
    parser.add_argument("--expect")
    parser.add_argument("--json", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--rollback")
    args = parser.parse_args()
    try:
        root = args.repo.resolve()
        if Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve() != root:
            raise ValueError("Use the Git repository root for --repo")
        if args.rollback:
            result = rollback(root, args.rollback)
        else:
            if not all([args.line, args.rule, args.path, args.tests]):
                parser.error("--path, --rule, --line and --tests are required")
            result = repair(
                root,
                args.path,
                args.rule,
                args.line,
                args.tests,
                args.runner,
                args.timeout,
                args.apply,
                args.expect,
            )
        if not args.json and "diff" in result:
            print(result.pop("diff"))
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"Correction blocked. {exc}\n")


if __name__ == "__main__":
    main()
