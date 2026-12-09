"""How long a frame takes to draw, per look, and where the time goes.

    uv run python tools/bench.py [PROJECT] [--look case|disc|player|tall|tall-draft] [--at SECONDS] [--frames N]

Draws N frames in a row from --at (default 60 frames from the first line) the way a render worker
does, in this process, without the encoder, and prints the painter's setup time, the milliseconds
per frame and the five functions with the most time of their own. PROJECT is a project folder
(default: the demo song). Without --look the project's current output is drawn as it is; a look
name switches the style to that look and shape first.
"""

import argparse
import cProfile
import json
import pstats
import time
from dataclasses import replace
from pathlib import Path

from coverlyric import render, timing
from coverlyric.project import Project

LOOKS = ("case", "disc", "player", "tall", "tall-draft")


def painter(project: Project, look: str | None):
    song, style = project.song(), project.style
    if look in ("case", "disc", "player"):
        style = replace(style, layout=look, shape="wide")
    elif look and look.startswith("tall") and not render.is_upright(style):
        style = replace(style, shape="tall")
    lines = tuple(timing.ready(project.lines))
    if not render.is_upright(style):
        lines, song = render.padded(lines, song, style)
    return render.painter(lines, song, style, draft=look == "tall-draft"), style, lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", nargs="?", type=Path)
    parser.add_argument("--look", choices=LOOKS)
    parser.add_argument("--at", type=float)
    parser.add_argument("--frames", type=int, default=60)
    args = parser.parse_args()
    folder = args.project or Path(render.__file__).parent / "demo"
    file = folder / "project.json" if (folder / "project.json").exists() else folder / "demo.json"
    project = Project.load(file)

    since = time.perf_counter()
    p, style, lines = painter(project, args.look)
    setup = time.perf_counter() - since
    fps = render.rate(style)
    start = args.at if args.at is not None else next((t for t, text in lines if text), 0.0)
    times = [start + i / fps for i in range(args.frames)]

    since = time.perf_counter()
    for t in times:
        p.raw(t)
    per = (time.perf_counter() - since) / len(times)

    render.forget_art()
    p, _, _ = painter(project, args.look)
    prof = cProfile.Profile()
    prof.enable()
    for t in times:
        p.raw(t)
    prof.disable()
    stats = pstats.Stats(prof).stats
    total = sum(v[2] for v in stats.values())
    top = sorted(((v[2], k) for k, v in stats.items()), reverse=True)[:5]
    print(
        json.dumps(
            {
                "look": args.look or (style.shape if render.is_upright(style) else style.layout),
                "frames": len(times),
                "from": round(start, 2),
                "setup_s": round(setup, 2),
                "ms_per_frame": round(per * 1000, 1),
                "top_own_ms": [
                    f"{Path(src).name}:{line} {name} {1000 * own / len(times):.1f} ({100 * own / total:.0f} %)"
                    for own, (src, line, name) in top
                ],
            },
            ensure_ascii=False,
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
