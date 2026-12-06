"""Session terminal and screen recordings."""

import json
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .configuration import (
    PLAYER,
    VIDEO_EXT,
)
from .context import Monitor, say
from .models import VideoState


def probe_duration(path: str) -> float | None:
    """Read a video duration."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return float(r.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def terminal(d: str, store: str, tid: str) -> None:
    """Render the session terminal recordings."""
    folder = str(Path(store) / "videos" / "terminal")
    try:
        names = sorted(
            (
                n
                for n in [entry.name for entry in Path(folder).iterdir()]
                if n.startswith(tid + "-turn") and n.endswith(".cast")
            ),
            key=lambda n: int(__import__("re").sub(r"\D", "", n[len(tid) + 5 :]) or 0),
        )
    except OSError:
        return
    if not names:
        return
    out = str(Path(d) / "terminal")
    Path(out).mkdir(exist_ok=True, parents=True)
    ansi = __import__("re").compile(r"\x1b\[[0-9;?]*[A-Za-z]")
    text, casts = [], []
    for n in names:
        with (Path(folder) / n).open(encoding="utf-8", errors="replace") as f:
            raw = f.read()
        with (Path(out) / n).open("w", encoding="utf-8") as f:
            f.write(raw)
        casts.append((n, raw))
        body = []
        for line in raw.splitlines()[1:]:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, list) and len(ev) == 3 and ev[1] == "o":
                body.append(ev[2])
        text.append(ansi.sub("", "".join(body)).replace("\r\n", "\n"))
    with (Path(out) / f"{tid}.txt").open("w", encoding="utf-8") as f:
        f.write("\n".join(text))
    players = "".join(
        f'<h2>{n[:-5]}</h2><div class="p" data-i="{i}"></div>\n' for i, (n, unused_record) in enumerate(casts)
    )
    recordings_json = json.dumps([r for unused_name, r in casts]).replace("</", "<\\/")
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Task {tid}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="{PLAYER}.css">
<style>body{{font-family:system-ui,sans-serif;margin:16px;background:#111;color:#ddd}}h1,h2{{font-weight:600}}
h2{{font-size:15px;color:#aaa}}.p{{margin-bottom:28px}}</style></head><body>
<h1>Task {tid}</h1><p>The agent's work as it happened, one player per message (the same text is in {tid}.txt).</p>
{players}<script src="{PLAYER}.min.js"></script><script>
const casts = {recordings_json};
document.querySelectorAll(".p").forEach(el => AsciinemaPlayer.create({{data: casts[+el.dataset.i]}}, el,
  {{fit: "width", idleTimeLimit: 2, speed: 2, theme: "monokai"}}));
</script></body></html>
"""
    with (Path(out) / f"{tid}.html").open("w", encoding="utf-8") as f:
        f.write(page)


@dataclass(frozen=True, slots=True)
class VideoSegment:
    """A watch segment and its concat trim points."""

    start: float
    path: str
    duration: float
    inpoint: float | None
    outpoint: float | None


def video_segments(store: str, begin: float, end: float, home: str | None = None) -> list[VideoSegment] | None:
    """Select concat segments, or return None when a recording is not ready."""
    folder = str(Path(store) / "videos" / "watch")
    segs = []
    try:
        names = sorted(
            n
            for n in [entry.name for entry in Path(folder).iterdir()]
            if n.startswith("watch-") and n.endswith(VIDEO_EXT)
        )
    except OSError:
        names = []
    for i, n in enumerate(names):
        try:
            t0 = time.mktime(time.strptime(n[6:21], "%Y%m%d-%H%M%S"))
        except ValueError:
            continue
        segs.append((t0, str(Path(folder) / n), i == len(names) - 1))
    if not segs:
        return []
    use = []
    for k, (t0, path, newest) in enumerate(segs):
        t1 = segs[k + 1][0] if k + 1 < len(segs) else None
        if t0 > end or (t1 is not None and t1 < begin):
            continue
        if newest and home is not None:
            src = str(Path(home) / "Videos" / "pcctl" / "watch" / Path(path).name)
            if Path(src).exists() and time.time() - Path(src).stat().st_mtime < 30:
                return None
        dur = probe_duration(path)
        if dur is None:
            return None
        inpoint = float(f"{begin - t0:.2f}") if begin > t0 else None
        outpoint = float(f"{max(end - t0, 0.5):.2f}") if end < t0 + dur else None
        use.append(VideoSegment(t0, path, dur, inpoint, outpoint))
    return use


def span_segments(
    store: str, spans: Sequence[tuple[float, float]], home: str | None = None
) -> list[VideoSegment] | None:
    """Select the concat segments of several spans, in order.

    Args:
        store: The store holding the recordings.
        spans: Ordered, non-overlapping (begin, end) times.
        home: The live home, to wait for a segment still being written.

    Returns:
        The segments, or None when a recording is not ready.
    """
    result: list[VideoSegment] = []
    for begin, end in spans:
        use = video_segments(store, begin, end, home)
        if use is None:
            return None
        result.extend(use)
    return result


def video(
    monitor: Monitor,
    d: str,
    spans: Sequence[tuple[float, float]],
    store: str | None = None,
    home: str | None = None,
    name: str = "screen.mp4",
) -> VideoState:
    """Assemble the session screen recording."""
    use = span_segments(store or monitor.config.store, spans, home or monitor.config.src)
    if use is None:
        return VideoState.PENDING
    if not use:
        return VideoState.NONE
    lst = str(Path(d) / f".{name}.txt")
    with Path(lst).open("w", encoding="utf-8") as f:
        for segment in use:
            f.write(f"file '{segment.path}'\n")
            if segment.inpoint is not None:
                f.write(f"inpoint {segment.inpoint:.2f}\n")
            if segment.outpoint is not None:
                f.write(f"outpoint {segment.outpoint:.2f}\n")
    (Path(d) / "video").mkdir(exist_ok=True, parents=True)
    out = str(Path(d) / "video" / name)
    r = subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            lst,
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            out + ".part.mp4",
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    Path(lst).unlink()
    if r.returncode != 0:
        say(f"sessions: ffmpeg: {r.stderr.strip()[-300:]}")
        return VideoState.PENDING
    Path(out + ".part.mp4").replace(out)
    return VideoState.DONE
