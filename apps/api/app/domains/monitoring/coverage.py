"""Account for real scheduled slots, including gaps when no worker was running."""

from collections.abc import Iterable
from datetime import datetime, timedelta

from app.domains.monitoring.scheduler import LEASE_SECONDS


def summarize_slots(
    revision: datetime,
    now: datetime,
    interval: int,
    slots: Iterable[datetime],
    *,
    window: timedelta = timedelta(days=1),
) -> dict:
    """Use the scheduler's original cadence, not probe completion times.

    A recently due slot can still be leased. Treat it as pending until a
    complete lease period has elapsed, even if another probe has finished.
    """
    if not 5 <= interval <= 86400:
        raise ValueError("Invalid check interval")
    step = timedelta(seconds=interval)
    start = max(0, (now - window - revision) // step + 1)
    stop = max(start, (now - revision) // step + 1)
    settled = min(stop, max(start, (now - timedelta(seconds=LEASE_SECONDS) - revision) // step + 1))
    observed = set()
    for stamp in slots:
        index, off_grid = divmod(stamp - revision, step)
        if start <= index < stop and not off_grid:
            observed.add(index)

    # Inspect at most one day of slots for one expanded monitor. Only the
    # five newest missing runs are serialized, even for alternating misses.
    pending = sum(i not in observed for i in range(settled, stop))
    missing = stop - start - pending - len(observed)
    gaps: list[dict[str, datetime | int]] = []
    i = settled - 1
    while missing and i >= start and len(gaps) < 5:
        if i in observed:
            i -= 1
            continue
        last = i
        while i >= start and i not in observed:
            i -= 1
        gaps.append(
            {
                "first": revision + step * (i + 1),
                "last": revision + step * last,
                "count": last - i,
            }
        )
    return {
        "expected": stop - start,
        "recorded": len(observed),
        "missing": missing,
        "pending": pending,
        "gaps": gaps,
    }
