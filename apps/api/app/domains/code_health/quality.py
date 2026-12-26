"""Read optional local CI reports without guessing which source a test exercises."""

import json
from pathlib import Path, PurePosixPath
from xml.parsers import expat

MAX_BYTES = 8 * 1024 * 1024
MAX_COUNT = 1_000_000


def _read(path: Path) -> str:
    if str(path).replace("\\", "/").startswith("//") or not path.is_file():
        raise ValueError("Expected a local report file")
    with path.open("rb") as report:
        data = report.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Quality report exceeds 8 MiB")
    return data.decode("utf-8-sig")


def _match(root: Path, raw: str, paths: set[str]) -> str | None:
    # Report paths are labels. Never open or resolve them on the filesystem.
    name = raw.replace("\\", "/")
    if not name.isprintable() or name.startswith("//") or ".." in name.split("/"):
        return None
    path = Path(name)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            return None
    label = PurePosixPath(path.as_posix()).as_posix()
    return label if label in paths and ":" not in label else None


def _unique_object(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate coverage JSON key")
    return result


def _coverage(text: str, root: Path, paths: set[str]) -> dict[str, dict]:
    try:
        report = json.loads(text, object_pairs_hook=_unique_object)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Invalid coverage JSON") from exc
    if not isinstance(report, dict) or not isinstance(report.get("files"), dict):
        raise ValueError("Expected a coverage.py files object")
    result = {}
    for name, entry in report["files"].items():
        key = _match(root, name, paths)
        if key is None:
            continue
        if key in result:
            raise ValueError("Multiple coverage entries for the same source file")
        summary = entry.get("summary") if isinstance(entry, dict) else None
        if not isinstance(summary, dict):
            raise ValueError("Missing coverage.py file summary")
        covered, total = summary.get("covered_lines"), summary.get("num_statements")
        if (
            type(covered) is not int
            or type(total) is not int
            or not 0 <= covered <= total <= MAX_COUNT
        ):
            raise ValueError("Invalid coverage.py line counts")
        result[key] = {"covered_lines": covered, "executable_lines": total}
    return result


def _junit(text: str, root: Path, paths: set[str], result: dict[str, dict]) -> None:
    # Stream events. Do not load test logs into a DOM or resolve entities.
    parser = expat.ParserCreate(namespace_separator="}")
    depth = nodes = 0
    case_depth = 0
    current = None
    failed = False

    def reject_doctype(*_):
        raise ValueError("JUnit reports cannot include a DTD")

    def start(tag: str, attrs: dict):
        nonlocal depth, nodes, case_depth, current, failed
        depth += 1
        nodes += 1
        if depth > 64 or nodes > 100_000:
            raise ValueError("JUnit report exceeds XML complexity limit")
        tag = tag.rsplit("}", 1)[-1]
        if depth == 1 and tag not in {"testsuite", "testsuites"}:
            raise ValueError("Expected a JUnit testsuite or testsuites root")
        if tag == "testcase":
            if case_depth:
                raise ValueError("Nested JUnit testcases are invalid")
            case_depth = depth
            current = _match(root, attrs.get("file", ""), paths)
            failed = False
        elif case_depth and depth == case_depth + 1 and tag in {"failure", "error"}:
            failed = True

    def end(_tag: str):
        nonlocal depth, case_depth
        if depth == case_depth:
            if current is not None:
                row = result.setdefault(current, {})
                row["tests"] = row.get("tests", 0) + 1
                row["failed_tests"] = row.get("failed_tests", 0) + int(failed)
            case_depth = 0
        depth -= 1

    parser.StartDoctypeDeclHandler = reject_doctype
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(text, True)
    except expat.ExpatError as exc:
        raise ValueError("Invalid JUnit XML") from exc


def read_quality(
    root: Path, coverage: Path | None, junit: Path | None, paths: set[str]
) -> dict[str, dict]:
    """Return only measured fields for exact paths in the scanner's source inventory."""
    root = root.resolve()
    try:
        result = _coverage(_read(coverage), root, paths) if coverage is not None else {}
        if junit is not None:
            _junit(_read(junit), root, paths, result)
        return result
    except OSError as exc:
        raise ValueError("Could not read local quality report") from exc
