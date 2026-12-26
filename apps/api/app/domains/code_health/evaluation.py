"""Out-of-sample evaluation of the live ranker using only local Git metadata.

Reserve the newest block as the original development benchmark. Each earlier
block starts from an empty inventory. Future commits update historical inputs
as they arrive but never change the weights or the activation decision.
"""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from app.domains.code_health.forecast import (
    HORIZON,
    _logit,
    _top_fifth,
    _validate,
    _windows,
    forecast,
    read_labels,
)
from app.domains.code_health.scan import git, read_events

BLOCK = 500
PREFIX = 400


def totals(groups, key):
    positives = sum(y * k for g in groups for (_, y), k in g.items())
    hits = 0.0
    reviewed = 0
    for group in groups:
        matched, budget = _top_fifth(group, key)
        hits += matched
        reviewed += budget
    return {"reviewed": reviewed, "positives": positives, "hits": hits}


def metrics(counts):
    reviewed, positives, hits = (counts[k] for k in ("reviewed", "positives", "hits"))
    return {
        "reviewed": reviewed,
        "positives": positives,
        "hits": round(hits, 6),
        "precision": round(hits / reviewed, 6) if reviewed else None,
        "recall": round(hits / positives, 6) if positives else None,
        "f1": round(2 * hits / (reviewed + positives), 6) if reviewed + positives else None,
    }


def evaluate_block(events, confirmed=False):
    if len(events) != BLOCK:
        raise ValueError(f"Expected {BLOCK} commits per block")
    groups, _ = _windows(events[:PREFIX])
    decision, weights = _validate(groups, confirmed=confirmed)
    test, _ = _windows(events, first_cutoff=PREFIX)
    if len(test) != (BLOCK - PREFIX) // HORIZON:
        raise ValueError("No candidate files for at least one evaluation window")

    scorers = {
        "change_count": lambda x: x[0],
        "past_fixes": lambda x: x[1],
        "recency": lambda x: x[4],
        "random_expectation": lambda x: 0,
    }
    if weights is not None:
        scorers["learned"] = lambda x: _logit(weights, x)
    # Explicit baseline for the study only. The UI instead drops forecast
    # points on rejection and still ranks static and imported evidence.
    scorers["gated_or_frequency"] = scorers[
        "learned" if decision["status"] == "active" else "change_count"
    ]
    return {
        "start": events[0].sha,
        "prefix_end": events[PREFIX - 1].sha,
        "end": events[-1].sha,
        "prefix_validation": decision,
        "test_windows": len(test),
        "test_rows": sum(g.total() for g in test),
        "counts": {k: totals(test, scorer) for k, scorer in scorers.items()},
    }


def evaluate(events, confirmed=False):
    if len(events) < 2 * BLOCK or len(events) % BLOCK:
        raise ValueError("Use at least two complete 500-commit blocks")
    development, _ = forecast(events[-BLOCK:], confirmed=confirmed)
    blocks = []
    pooled = defaultdict(list)
    for start in range(0, len(events) - BLOCK, BLOCK):
        result = evaluate_block(events[start : start + BLOCK], confirmed)
        counts = result.pop("counts")
        for name, values in counts.items():
            pooled[name].append(values)
        if "learned" in counts:
            pooled["change_count_on_learned_blocks"].append(counts["change_count"])
        result["scores"] = {name: metrics(c) for name, c in counts.items()}
        blocks.append(result)
    return {
        "revision": events[-1].sha,
        "label_source": "linked file changes" if confirmed else "commit subject proxy",
        "non_merge_commits": len(events),
        "block_commits": BLOCK,
        "prefix_commits": PREFIX,
        "horizon": HORIZON,
        "development_excluded_from_pool": development,
        "blocks": blocks,
        "pooled": {
            name: {
                "blocks": len(rows),
                **metrics({k: sum(r[k] for r in rows) for k in ("reviewed", "positives", "hits")}),
            }
            for name, rows in pooled.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--blocks", type=int, default=7, choices=range(2, 11))
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.revision != "HEAD" and not re.fullmatch(
        r"(?:[0-9a-f]{40}|[0-9a-f]{64})", args.revision
    ):
        parser.error("Specify HEAD or a full lowercase commit ID")
    revision = git(args.repo, "rev-parse", "--verify", args.revision + "^{commit}").strip()
    events = read_events(args.repo, revision, read_labels(args.labels), limit=BLOCK * args.blocks)
    if len(events) != BLOCK * args.blocks:
        parser.error("Not enough non-merge commits for the requested block count")
    result = evaluate(events, confirmed=args.labels is not None)
    result["checkout"] = revision
    body = json.dumps(result, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(body + "\n", encoding="utf-8")
    else:
        print(body)


if __name__ == "__main__":
    main()
