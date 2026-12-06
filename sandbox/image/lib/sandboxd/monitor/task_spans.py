"""The stretches of a task container's life when one of its turns was running."""

import json
from pathlib import Path

# the task's terminal window stays on screen 20 s after a turn ends (task-view --linger 20)
TAIL_S = 25.0
# the recording also shows the seconds just before a turn starts
LEAD_S = 2.0


def task_spans(tasks: Path, task: str, started: float, ended: float) -> tuple[tuple[float, float], ...]:
    """Select the times to show of a task's screen: each turn, not the idle wait for a reply.

    Args:
        tasks: The folder holding the tasks' folders.
        task: The task ID.
        started: When the task's container started.
        ended: When it was removed, or the session's last activity.

    Returns:
        Ordered, non-overlapping (begin, end) spans in seconds since the epoch; the whole container life when
        the task's turns cannot be read.
    """
    whole = ((started - LEAD_S, ended + LEAD_S),)
    folder = tasks / task
    try:
        turns = json.loads((folder / "task.json").read_text(encoding="utf-8"))["turns"]
        spans = []
        for turn in turns:
            begin = float(turn["started"]) - LEAD_S
            try:
                end = (folder / f"turn-{int(turn['n'])}.exit").stat().st_mtime + TAIL_S
            except OSError:
                # a turn without its exit file is running, or was lost with its container
                end = ended + LEAD_S
            spans.append((begin, min(end, ended + LEAD_S)))
    except (OSError, ValueError, TypeError, KeyError):
        return whole
    merged: list[tuple[float, float]] = []
    for begin, end in sorted(spans):
        if end <= begin:
            continue
        if merged and begin <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((begin, end))
    return tuple(merged) or whole
