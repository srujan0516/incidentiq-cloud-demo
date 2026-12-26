"""Run from apps/api with python -m app.domains.code_health.scan --repo ../.."""

import argparse
import ast
import csv
import getpass
import json
import os
import re
import subprocess
import sys
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import httpx

from app.domains.code_health.forecast import forecast, parse_history, read_labels
from app.domains.code_health.python_rules import PythonReview
from app.domains.code_health.quality import read_quality
from app.domains.code_health.signals import WEIGHTS, Finding, Module, Snapshot, rank

SOURCE = {".py", ".ts", ".tsx", ".js", ".jsx"}
EXCLUDED = {
    "vendor",
    "dist",
    "build",
    "node_modules",
    ".next",
    "coverage",
    ".venv",
    "venv",
    "__pycache__",
}


def supported(name):
    path = Path(name)
    return (
        path.suffix.lower() in SOURCE
        and not EXCLUDED.intersection(path.parts)
        and not name.endswith((".d.ts", ".min.js"))
    )


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args],
        timeout=45,
    ).decode("utf-8", errors="replace")


def read_events(root, head, labels=None, *, limit=500):
    # A NUL cannot appear in a Git filename. Ignore merge commits and avoid
    # treating giant imports as intentional fixes for every file they touch.
    raw = (
        git(
            root,
            "log",
            "-n",
            str(limit),
            "--no-merges",
            "--no-renames",
            "-z",
            "--topo-order",
            # Keep an empty subject from becoming another double-NUL delimiter.
            "--format=%x00%x00%H%x00 %s",
            "--name-status",
            head,
        )
        if head != "uncommitted"
        else ""
    )
    return parse_history(raw, supported, labels)


def history(root, head, labels=None):
    changed, fixed = Counter(), Counter()
    records = read_events(root, head, labels)
    for event in records:
        changed.update(event.fixes if event.bulk else event.files)
        fixed.update(event.fixes)
    return records, changed, fixed


def inspect_source(path, source):
    findings = []

    def flag(name, line):
        findings.append(Finding(rule=name, line=line))

    if path.suffix.lower() == ".py":
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError) as exc:
            flag("syntax", getattr(exc, "lineno", None) or 1)
            return findings

        PythonReview(flag).visit(tree)
    else:
        # Lexical hint only. Deliberately avoid evaluating untrusted JS.
        for match in re.finditer(r"\bcatch\s*(?:\([^(){}]*\))?\s*\{\s*\}", source):
            flag("empty_catch", source.count("\n", 0, match.start()) + 1)
            if len(findings) == 8:
                break
    return sorted(findings, key=lambda f: -WEIGHTS[f.rule])[:8]


def defect_counts(file):
    counts = defaultdict(set)
    if file:
        with file.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream)
            if not {"path", "defect_id"}.issubset(rows.fieldnames or []):
                raise ValueError("Use a CSV with path and defect_id columns")
            for row in rows:
                if not row.get("path") or not (row.get("defect_id") or "").strip():
                    raise ValueError("Missing path or defect ID")
                counts[row["path"].replace("\\", "/")].add(row["defect_id"].strip())
    return {path: len(values) for path, values in counts.items()}


def scan(repo, defects=None, *, labels=None, coverage=None, junit=None):
    root = Path(git(repo, "rev-parse", "--show-toplevel").strip()).resolve()
    head = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", "HEAD"],
        text=True,
        capture_output=True,
        timeout=10,
    )
    if head.returncode not in (0, 1):
        head.check_returncode()
    revision = head.stdout.strip() or "uncommitted"
    events, changes, fixes = history(root, revision, read_labels(labels))
    model, predictions = forecast(events, confirmed=labels is not None)
    dirty = bool(git(root, "status", "--porcelain", "-z"))
    counts = defect_counts(defects)
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    quality = read_quality(root, coverage, junit, {p for p in paths if supported(p)})
    modules, skipped = [], 0
    for name in sorted(set(paths)):
        path = root / name
        if path.suffix.lower() not in SOURCE or EXCLUDED.intersection(Path(name).parts):
            continue
        if (
            path.name.endswith((".min.js", ".d.ts"))
            or len(name) > 320
            or not name.isprintable()
            or path.is_symlink()
            or not path.resolve().is_relative_to(root)
            or not path.is_file()
            or path.stat().st_size > 512_000
        ):
            skipped += 1
            continue
        if len(modules) >= 2000:
            raise ValueError(
                "More than 2,000 modules. Split this repository into smaller scan targets."
            )
        try:
            source = path.read_text(encoding="utf-8-sig")
            findings = inspect_source(path, source)
        except (UnicodeError, OSError, RecursionError):
            skipped += 1
            continue
        modules.append(
            Module(
                path=name,
                changes=changes.get(name, 0),
                fix_commits=fixes.get(name, 0),
                confirmed_defects=counts.pop(name, 0),
                findings=findings,
                prediction=predictions.get(name),
                **quality.get(name, {}),
            )
        )
    if counts:
        raise ValueError(
            f"{len(counts)} defect paths did not match scanned files. Check repository-relative paths."
        )
    return Snapshot(
        revision=revision,
        dirty=dirty,
        commits=len(events),
        skipped=skipped,
        modules=modules,
        model=model,
    )


def publish(snapshot, project, email, password):
    with httpx.Client(
        base_url="http://127.0.0.1:3000/api/v1/", timeout=20, trust_env=False
    ) as client:
        session = client.post("auth/login", json={"email": email, "password": password})
        session.raise_for_status()
        client.headers["Authorization"] = "Bearer " + session.json()["access_token"]
        orgs = client.get("auth/me").raise_for_status().json()["organizations"]
        for org in orgs:
            client.headers["X-Organization-ID"] = org["id"]
            projects = client.get("tenancy/projects").raise_for_status().json()
            if any(p["id"] == str(project) for p in projects):
                client.headers["X-Project-ID"] = str(project)
                response = client.post("code-health", json=snapshot.model_dump())
                response.raise_for_status()
                return
        raise ValueError("Project is unavailable to this account")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--defects", type=Path, help="Optional confirmed defect CSV")
    parser.add_argument(
        "--labels",
        type=Path,
        help="Historical CSV of confirmed fixes with commit,path. Replaces title-based labeling.",
    )
    parser.add_argument(
        "--coverage", type=Path, help="coverage.py JSON with repository-relative or absolute paths"
    )
    parser.add_argument(
        "--junit", type=Path, help="JUnit XML with explicit testcase file attributes"
    )
    parser.add_argument("--project", type=uuid.UUID, help="Publish locally to this project")
    parser.add_argument("--watch", action="store_true", help="Check for changes every 60 seconds")
    parser.add_argument(
        "--fail-on",
        type=int,
        choices=range(1, 101),
        metavar="POINTS",
        help="Exit 1 if any file meets this review threshold",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.watch and args.fail_on:
        parser.error("Use --fail-on only for a single scan")
    email = password = None
    if args.project:
        email = os.getenv("LAB_EMAIL") or input("Local account email: ")
        password = os.getenv("LAB_PASSWORD") or getpass.getpass("Local account password: ")
    previous = None
    while True:
        try:
            snapshot = scan(
                args.repo,
                args.defects,
                labels=args.labels,
                coverage=args.coverage,
                junit=args.junit,
            )
        except subprocess.TimeoutExpired:
            if not args.watch:
                raise
            print("Git timed out. Retrying in one minute.", file=sys.stderr)
            time.sleep(60)
            continue
        if previous != snapshot:
            result = rank(snapshot)
            if args.project:
                try:
                    publish(snapshot, args.project, email, password)
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    if not args.watch:
                        raise
                    if isinstance(exc, httpx.HTTPStatusError):
                        status = exc.response.status_code
                        if status not in {408, 429} and status < 500:
                            raise
                    print("Local API unavailable. Retrying in one minute.", file=sys.stderr)
                    time.sleep(60)
                    continue
            if args.json:
                print(json.dumps(result))
            else:
                print(
                    f"{result['scanned']} files, {result['flagged']} with findings, {snapshot.commits} commits, {snapshot.skipped} skipped"
                )
                print(f"Forecast {result['model']['status']} · {result['model']['reason']}")
                for row in result["modules"][:10]:
                    print(
                        f"{row['score']:3}  {row['path']}  ({row['fix_commits']} fix commits, {row['confirmed_defects']} confirmed defects)"
                    )
                    for finding in row["findings"]:
                        print(f"     L{finding['line']} {finding['rule']} - {finding['advice']}")
            previous = snapshot
            if args.fail_on and result["modules"][0]["score"] >= args.fail_on:
                raise SystemExit(1)
        if not args.watch:
            break
        time.sleep(60)


if __name__ == "__main__":
    main()
