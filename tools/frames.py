"""Frame check for a change that must not change the picture: draw a fixed set of frames of every
look and effect with two versions of coverlyric and compare them byte for byte.

    uv run python tools/frames.py compare [REF]
    uv run python tools/frames.py dump OUT.json [--src DIR] [--png DIR] [--only NAME,...]

`compare` draws the set with REF (default origin/main, its src/ taken with git archive) and with this
checkout, each in a process of its own so no cache carries over, and lists every frame that differs
with its count of differing pixels. It exits 1 when any frame differs. Both sides use the cases in
this file and the demo song of this checkout; a case whose style keys REF does not know is listed as
new and not compared. Two cases also go through the render workers (two of them) and the encoder
(libx264 on one thread, so the encode does not depend on how busy the PC is), and compare the
decoded frames.
"""

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "src" / "coverlyric" / "demo"

# The demo tune is 18 s. An empty entry makes a gap long enough for the interlude looks, and one at
# the end lets the end title come in.
LINES = (
    (2.0, "첫 번째 줄이에요"),
    (4.5, "두 번째 줄은 조금 길어요"),
    (6.6, ""),
    (11.0, "세 번째 줄"),
    (13.0, "마지막 줄입니다"),
    (15.4, ""),
)
WIDE_TIMES = (0.4, 1.6, 2.2, 3.0, 4.7, 7.6, 9.4, 11.2, 13.6, 16.2, 17.6)
CLIP = {"clip_from": 1.8, "clip_to": 14.6}
TALL_TIMES = (1.8, 2.1, 3.3, 4.6, 5.2, 11.1, 13.2, 14.4, 14.9)

DISC = {"upright_look": "disc", "highlight": "letter", "bars": True}
FX = {"disc_glow": 0.5, "disc_rainbow": 0.4, "disc_shake": 0.5}
LOOP = {"loop": True, "loop_blend": 0.4, "loop_lead": 1.0}

# name: (style keys, song extras, times on the video's clock)
CASES: dict[str, tuple[dict, dict, tuple[float, ...]]] = {
    "case": ({}, {}, WIDE_TIMES),
    "case-plain": (
        {"drift": False, "case_haze": 0.0, "tilt": 12.0, "reflection": True},
        {},
        WIDE_TIMES,
    ),
    "case-styled": (
        {
            "tone": "warm",
            "vignette": 0.4,
            "floor": 0.5,
            "bar": True,
            "band_quick": True,
            "lyric_edge": "outline",
            "spin": 0.0,
        },
        {},
        WIDE_TIMES,
    ),
    "case-titles": (
        {"intro": 1.5, "opening_hold": True, "outro_title": 16.0, "outro_gap": 0.4},
        {"title_image": "cover.png"},
        WIDE_TIMES,
    ),
    "case-bars": ({"interlude": "bars"}, {}, WIDE_TIMES),
    "case-ridges": ({"interlude": "ridges", "interlude_ink": "black"}, {}, WIDE_TIMES),
    "case-brush": ({"interlude": "brush"}, {}, WIDE_TIMES),
    "case-lead": ({"lead": 1.0, "tail": 1.0}, {}, WIDE_TIMES),
    "case-anim": ({"anim_scale": 0.5, "anim_above": False}, {"anim": ("cover.png",)}, WIDE_TIMES),
    "disc": ({"layout": "disc"}, {}, WIDE_TIMES),
    "disc-tilt": ({"layout": "disc", "tilt": -10.0, "floor": 0.4, "drift": False}, {}, WIDE_TIMES),
    "player": ({"layout": "player"}, {"album": "앨범", "released": "2026.01.01"}, WIDE_TIMES),
    "player-still": ({"layout": "player", "spin": 0.0, "drift": False}, {}, WIDE_TIMES),
    "tall-cover": ({"shape": "tall", **CLIP}, {}, TALL_TIMES),
    "tall-letter": (
        {
            "shape": "tall",
            "highlight": "letter",
            "bars": True,
            "bars_top": "위",
            "bars_bottom": "아래",
            **CLIP,
        },
        {},
        TALL_TIMES,
    ),
    "tall-disc": ({"shape": "tall", **DISC, **CLIP}, {}, TALL_TIMES),
    "tall-disc-fx": ({"shape": "tall", **DISC, **FX, "disc_wear": "worn", **CLIP}, {}, TALL_TIMES),
    "tall-hook": (
        {
            "shape": "tall",
            **DISC,
            "hook": "첫 줄|둘째 줄",
            "hook_hi": "둘째",
            "crop_top": 90,
            **CLIP,
        },
        {},
        TALL_TIMES,
    ),
    "tall-loop": ({"shape": "tall", **DISC, **FX, **LOOP, **CLIP}, {}, TALL_TIMES),
    "square": ({"shape": "square", "tone": "cool", **CLIP}, {}, TALL_TIMES),
    "portrait": ({"shape": "portrait", **DISC, **CLIP}, {}, TALL_TIMES),
    "overlay-wide": ({"video_band": "paper"}, {"video": "clip.mp4"}, WIDE_TIMES),
    "overlay-tall": (
        {"shape": "tall", "highlight": "letter", "video_text": "low", "video_band": "dark", **CLIP},
        {"video": "clip.mp4"},
        TALL_TIMES,
    ),
}
DRAFT = ("tall-disc", "tall-disc-fx")
# Through the render workers and the encoder: (case, span on the video's clock).
RENDERED = {"case": (2.8, 3.8), "tall-loop": (13.6, 14.6)}


def letters_of(lines):
    """Letter times for every sung line, 0.2 s apart from just after its start."""
    return tuple(
        (start, text, tuple(start + 0.05 + 0.2 * i for i in range(len(text.replace(" ", "")))))
        for start, text in lines
        if text
    )


def assets(folder: Path) -> Path:
    """The demo song, its cover and a short video, in a folder both sides read."""
    from coverlyric import media

    for name in ("tone.wav", "cover.png"):
        (folder / name).write_bytes((DEMO / name).read_bytes())
    subprocess.run(
        [
            media.ffmpeg(),
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=24",
            "-t",
            "6",
            "-pix_fmt",
            "yuv420p",
            str(folder / "clip.mp4"),
        ],
        check=True,
    )
    return folder


def song_of(render, folder: Path, extras: dict):
    paths = {k: str(folder / v) for k, v in extras.items() if k in ("video", "title_image")}
    if "anim" in extras:
        paths["anim"] = tuple(str(folder / v) for v in extras["anim"])
    kept = {k: v for k, v in extras.items() if k in ("album", "released")}
    return render.Song(
        str(folder / "tone.wav"),
        str(folder / "cover.png"),
        "데모 노래",
        "가사 영상 만들기",
        duration=18.0,
        letters=letters_of(LINES),
        **paths,
        **kept,
    )


def setup(render, folder: Path, name: str):
    keys, extras, _ = CASES[name]
    style = render.Style.from_dict(keys)
    if unknown := set(keys) - set(style.to_dict()):
        raise KeyError(f"style keys it does not know: {sorted(unknown)}")
    song = song_of(render, folder, extras)
    lines = LINES
    if not render.is_upright(style) and not song.video:
        lines, song = render.padded(lines, song, style)
    return lines, song, style


def png(raw: bytes, size: tuple[int, int], mode: str, path: Path) -> None:
    from PIL import Image

    Image.frombytes(mode, size, raw).save(path)


def decoded(video: Path, size: tuple[int, int]) -> list[bytes]:
    from coverlyric import media

    run = subprocess.run(
        [
            media.ffmpeg(),
            "-v",
            "error",
            "-i",
            str(video),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    step = size[0] * size[1] * 3
    return [run.stdout[i : i + step] for i in range(0, len(run.stdout), step)]


def dump(out: Path, folder: Path, shots: Path | None, only: set[str] | None) -> None:
    import coverlyric
    from coverlyric import render

    found: dict[str, dict[str, str]] = {}
    for name, (_, _, times) in CASES.items():
        for draft in (False, True) if name in DRAFT else (False,):
            key = name + ("@draft" if draft else "")
            if only and key not in only:
                continue
            try:
                lines, song, style = setup(render, folder, name)
            except KeyError as e:
                found[key] = {"new": str(e)}
                continue
            p = render.painter(lines, song, style, draft=draft)
            size = render.frame_size(style)
            found[key] = {}
            for t in times:
                raw = p.raw(t)
                found[key][f"{t:.2f}"] = hashlib.sha256(raw).hexdigest()
                if shots:
                    png(raw, size, "RGBA", shots / f"{key}_{t:.2f}.png")
    os.environ["COVERLYRIC_ENCODER"] = "libx264"
    # With two frame threads x264 encodes the same frames a little differently depending on how
    # fast the workers hand them over, so a busy PC changed the rendered cases (#108).
    from coverlyric import media

    x264 = media.ENCODERS["libx264"]
    if "-threads" in x264:
        x264[x264.index("-threads") + 1] = "1"
    for name, span in RENDERED.items():
        key = name + "@render"
        if only and key not in only:
            continue
        try:
            lines, song, style = setup(render, folder, name)
        except KeyError as e:
            found[key] = {"new": str(e)}
            continue
        video = folder / f"{name}.mp4"
        render.render(
            video, lines, song, style, 2, span, report=lambda *_: None, note=lambda *_: None
        )
        size = render.frame_size(style)
        found[key] = {}
        for k, raw in enumerate(decoded(video, size)):
            found[key][f"{k:03d}"] = hashlib.sha256(raw).hexdigest()
            if shots:
                png(raw, size, "RGB", shots / f"{key}_{k:03d}.png")
    found["_from"] = {"src": str(Path(coverlyric.__file__).parent)}
    out.write_text(json.dumps(found, indent=1, ensure_ascii=False), encoding="utf-8")


def side(src: Path | None, folder: Path, out: Path, shots: Path | None = None, only=None) -> dict:
    args = [sys.executable, __file__, "dump", str(out), "--assets", str(folder)]
    if src:
        args += ["--src", str(src)]
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
        args += ["--png", str(shots)]
    if only:
        args += ["--only", ",".join(sorted(only))]
    subprocess.run(args, check=True)
    return json.loads(out.read_text(encoding="utf-8"))


def pixels(a: Path, b: Path) -> tuple[int, int]:
    """Differing pixels and the largest difference of one channel."""
    import numpy as np
    from PIL import Image

    x, y = np.asarray(Image.open(a)).astype(int), np.asarray(Image.open(b)).astype(int)
    if x.shape != y.shape:
        return -1, -1
    d = np.abs(x - y)
    return int(d.any(axis=-1).sum()), int(d.max())


def compare(ref: str) -> int:
    with tempfile.TemporaryDirectory(prefix="frames-") as tmp:
        tmp = Path(tmp)
        tar = subprocess.run(
            ["git", "-C", str(ROOT), "archive", "--format=tar", ref, "src"],
            capture_output=True,
            check=True,
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            t.extractall(tmp / "base", filter="data")
        (tmp / "assets").mkdir()
        folder = assets(tmp / "assets")
        base = side(tmp / "base" / "src", folder, tmp / "base.json")
        head = side(None, folder, tmp / "head.json")
        if base.pop("_from")["src"] == head.pop("_from")["src"]:
            sys.exit("both sides imported the same coverlyric")
        differ: dict[str, list[str]] = {}
        same = new = 0
        for key, frames in head.items():
            if "new" in frames or "new" in base.get(key, {"new": ""}):
                print(f"{key}: new, not compared ({frames.get('new') or base[key].get('new', '')})")
                new += 1
                continue
            for t, sha in frames.items():
                if base[key].get(t) == sha:
                    same += 1
                else:
                    differ.setdefault(key, []).append(t)
        if differ:
            side(tmp / "base" / "src", folder, tmp / "b.json", tmp / "b", set(differ))
            side(None, folder, tmp / "h.json", tmp / "h", set(differ))
            print("| case | time | differing px | largest channel difference |\n|---|---|---|---|")
            for key, times in differ.items():
                for t in times:
                    n, most = pixels(tmp / "b" / f"{key}_{t}.png", tmp / "h" / f"{key}_{t}.png")
                    print(f"| {key} | {t} | {n} | {most} |")
        print(
            f"{same} frames identical, {sum(map(len, differ.values()))} differ, {new} cases new ({ref} vs this checkout)"
        )
        return 1 if differ else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("compare")
    c.add_argument("ref", nargs="?", default="origin/main")
    d = sub.add_parser("dump")
    d.add_argument("out", type=Path)
    d.add_argument("--assets", type=Path)
    d.add_argument("--src", type=Path)
    d.add_argument("--png", type=Path)
    d.add_argument("--only")
    args = parser.parse_args()
    if args.command == "compare":
        sys.exit(compare(args.ref))
    if args.src:
        sys.path.insert(0, str(args.src))
    if args.assets is None:
        args.assets = assets(Path(tempfile.mkdtemp(prefix="frames-")))
    dump(args.out, args.assets, args.png, set(args.only.split(",")) if args.only else None)


if __name__ == "__main__":
    main()
