"""Learn a local file ranking from past changes, with a forward-only validation gate."""

import csv
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

HORIZON = 5
FIX = re.compile(r"\b(?:fix(?:es|ed)?|bugfix|hotfix|regression|revert)\b", re.I)
DRIVERS = (
    "past changes",
    "past fixes",
    "recent changes",
    "recent fixes",
    "recency",
    "small changes",
)


@dataclass(frozen=True)
class Change:
    sha: str
    files: frozenset[str]
    fixes: frozenset[str]
    deleted: frozenset[str] = frozenset()
    bulk: bool = False


def read_labels(file: Path | None) -> dict[str, set[str]] | None:
    """Exact observed fixes only. Untimed totals are never used as training targets."""
    if file is None:
        return None
    labels: dict[str, set[str]] = defaultdict(set)
    with file.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if not {"commit", "path"}.issubset(rows.fieldnames or ()):
            raise ValueError("Expected commit and path columns")
        for row in rows:
            sha = row.get("commit") or ""
            if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha) or not row.get("path"):
                raise ValueError("Use full lowercase commit IDs and repository-relative paths")
            labels[sha].add(row["path"].replace("\\", "/"))
    if not labels:
        raise ValueError("No confirmed fix labels provided")
    return labels


def parse_history(raw, supported, labels=None):
    events = []
    remaining = dict(labels or {})
    for record in raw.split("\0\0"):
        if not record.strip("\0\n"):
            continue
        sha, title, *fields = record.strip("\0").split("\0")
        if len(fields) % 2:
            raise ValueError("Unexpected Git log record")
        changes = {
            name: status.strip()
            for status, name in zip(fields[::2], fields[1::2], strict=True)
            if supported(name)
        }
        files = frozenset(changes)
        deleted = frozenset(k for k, v in changes.items() if v == "D")
        bulk = len(fields) > 200
        if labels is not None:
            fixes = frozenset(remaining.pop(sha, ()))
            if fixes - files:
                raise ValueError("A confirmed fix does not match the indicated commit and file")
        else:
            fixes = files if not bulk and FIX.search(title) else frozenset()
        events.append(Change(sha, files, fixes, deleted, bulk))
    if remaining:
        raise ValueError("Confirmed fixes must be in the selected non-merge history")
    return list(reversed(events))


def _features(touches, now):
    latest = touches[-1][0]
    recent = [t for t in touches if t[0] > now - 20]
    return (
        math.log1p(len(touches)),
        math.log1p(sum(t[1] for t in touches)),
        math.log1p(len(recent)),
        math.log1p(sum(t[1] for t in recent)),
        1 / (1 + (now - latest) / 5),
        sum(t[2] for t in touches) / len(touches),
    )


def _windows(events, *, first_cutoff=10):
    # A candidate has to be known at the cutoff. Never choose training rows using
    # the checkout at HEAD, which would omit files removed later in the history.
    seen = defaultdict(list)
    groups = []
    for i, change in enumerate(events, start=1):
        for name in change.files:
            if name in change.deleted:
                seen.pop(name, None)
            elif not change.bulk or name in change.fixes:
                seen[name].append((i, name in change.fixes, len(change.files) <= 3))
        if len(seen) > 10000:
            raise ValueError("Historical file inventory exceeds 10,000 paths")
        if i >= first_cutoff and i % HORIZON == 0 and i + HORIZON <= len(events) and seen:
            future = set().union(*(event.fixes for event in events[i : i + HORIZON]))
            # One vector per distinct feature pattern. No path or actor identifiers.
            groups.append(
                Counter((_features(t, i), int(path in future)) for path, t in seen.items())
            )
    return groups, {path: _features(t, len(events)) for path, t in seen.items()}


def _fit(counts):
    # Full batch, class-balanced regularized logistic ranking. Inputs are bounded
    # by the 500-commit history. A class-balanced logit is not a calibrated rate.
    n = sum(counts.values())
    pos = sum(k * y for (_, y), k in counts.items())
    w = [0.0] * (1 + len(DRIVERS))
    rows = [
        ((1.0, *x), y, k / (2 * (pos if y else n - pos))) for (x, y), k in sorted(counts.items())
    ]
    for _ in range(55):
        grad = [0.0] + [v * 0.03 for v in w[1:]]
        for x, y, weight in rows:
            z = sum(a * b for a, b in zip(w, x, strict=True))
            error = (1 / (1 + math.exp(-z)) - y) * weight
            for j, val in enumerate(x):
                grad[j] += val * error
        w = [a - 0.12 * b for a, b in zip(w, grad, strict=True)]
    return w


def _top_fifth(group, key):
    # Fractional credit at ties prevents lexical filename ordering from deciding
    # the winner. Each window uses the same review budget for both rankers.
    budget = math.ceil(sum(group.values()) / 5)
    bins = defaultdict(Counter)
    for (x, y), count in group.items():
        bins[key(x)][y] += count
    hits, left = 0.0, budget
    for score in sorted(bins, reverse=True):
        freq = bins[score]
        take = min(left, freq.total())
        hits += take * freq[1] / freq.total()
        left -= take
        if not left:
            break
    return hits, budget


def _logit(weights, x):
    return weights[0] + sum(a * b for a, b in zip(weights[1:], x, strict=True))


def _validate(groups, confirmed=False):
    """Train and compare on the known prefix only. Keep rejected weights for offline study."""
    split = len(groups) * 7 // 10
    train = Counter()
    for group in groups[:split]:
        train.update(group)
    positives = sum(k * y for (_, y), k in train.items())
    val = groups[split:]
    vp = sum(k * y for g in val for (_, y), k in g.items())
    metadata = {
        "status": "insufficient",
        "target": "Confirmed fix in the next 5 commits"
        if confirmed
        else "Fix-related commit in the next 5 commits",
        "training_rows": train.total(),
        "positives": positives,
        "validation_rows": sum(g.total() for g in val),
        "validation_positives": vp,
        "precision_at_20": None,
        "baseline_at_20": None,
        "reason": "More history is needed to compare future fixes with the change-count baseline.",
    }
    if split < 6 or len(val) < 3 or positives < 15 or train.total() - positives < 15 or vp < 3:
        return metadata, None
    weights = _fit(train)

    def precision(key):
        samples = [_top_fifth(g, key) for g in val]
        return round(sum(h for h, _ in samples) / sum(n for _, n in samples), 6)

    model, baseline = precision(lambda x: _logit(weights, x)), precision(lambda x: x[0])
    metadata.update(
        precision_at_20=model,
        baseline_at_20=baseline,
        reviewed_at_20=sum(math.ceil(group.total() / 5) for group in val),
    )
    if model <= baseline:
        metadata.update(
            status="baseline",
            reason="Learned ranking did not beat change frequency on the later commits.",
        )
        return metadata, weights
    metadata.update(
        status="active",
        reason="The learned ranking found more future fixes in the top fifth of files on later commits.",
    )
    return metadata, weights


def forecast(events, confirmed=False):
    groups, current = _windows(events)
    metadata, weights = _validate(groups, confirmed)
    if weights is None or metadata["status"] != "active":
        return metadata, {}
    predictions = {}
    for name, x in current.items():
        effects = [a * b for a, b in zip(weights[1:], x, strict=True)]
        predictions[name] = {
            "risk": round(100 / (1 + math.exp(-_logit(weights, x)))),
            "driver": DRIVERS[max(range(len(effects)), key=lambda j: abs(effects[j]))],
        }
    return metadata, predictions
