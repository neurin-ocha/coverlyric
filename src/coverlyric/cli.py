"""The command line for people and agents: a project is a folder, each fix is one command, and every
command can answer in JSON."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import fields, replace
from pathlib import Path

from . import auto, jobs, join, media, render, tall, timing
from .project import Output, Project

NOTE_TEXT = {
    "unplaced": "not found: placed between the lines around it",
    "doubtful": "within 1 s of the line before",
    "differs": "heard differently",
}
CHECK = ("unplaced", "doubtful")  # notes that make --strict exit 4; "differs" only reports
TEXT_KEYS = ("title", "artist", "album", "released")
STYLE_KEYS = tuple(f.name for f in fields(render.Style))
COMMANDS = (
    "render",
    "still",
    "project",
    "auto",
    "words",
    "make",
    "chorus",
    "align",
    "check",
    "retake",
    "sections",
    "srt",
    "output",
)


class Usage(Exception):
    """A command that cannot run as given; exit code 2, like argparse."""


def seconds(text: str) -> float:
    """A time as typed: 72.4, 1:12.4, 1:02:03 or with a sign for a shift (-0.3, +1)."""
    raw = text.strip()
    sign = -1.0 if raw.startswith("-") else 1.0
    parts = raw.lstrip("+-").split(":")
    try:
        if not 1 <= len(parts) <= 3 or any(p == "" for p in parts):
            raise ValueError
        value = sum(float(p) * 60**i for i, p in enumerate(reversed(parts)))
    except ValueError:
        raise Usage(f"not a time: {text!r} (use 72.4 or 1:12.4)") from None
    return sign * value


def clock(t: float | None) -> str:
    if t is None:
        return "-"
    cs = round(t * 100)
    return f"{cs // 6000}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def project_file(path: Path) -> Path:
    return path / "project.json" if path.is_dir() else path


def load(path: Path, output: str | None = None) -> tuple[Project, Path]:
    """The project, working on `output` (--output) or else its current output, and its file."""
    file = project_file(path)
    if not file.is_file():
        raise FileNotFoundError(f"no project at {path} (a folder with project.json, or the file)")
    project = Project.load(file)
    use(project, output)
    return project, file


def copy_in(source: Path, folder: Path, stem: str) -> str:
    """Copy a song or cover into the project folder as stem + its suffix. Files already in the folder
    are never replaced: another file under that name stops the command."""
    if not source.is_file():
        raise FileNotFoundError(f"no file at {source}")
    target = folder / f"{stem}{source.suffix.lower()}"
    if target.exists():
        if target.resolve() == source.resolve():
            return target.name
        raise Usage(f"{target} already exists; use an empty folder for a new project")
    shutil.copyfile(source, target)
    return target.name


def song_in(source: Path, folder: Path) -> str:
    """The song into the project folder. From a video, such as a phone's screen recording, only its
    sound is kept, from its own start: its sound often starts a little after its picture, and the
    lyric times must match the song file the user gets, not the video."""
    if not source.is_file():
        raise FileNotFoundError(f"no file at {source}")
    late = media.recording(str(source))
    if late is None:
        return copy_in(source, folder, "song")
    target = folder / "song.flac"
    if target.exists():
        raise Usage(f"{target} already exists; use an empty folder for a new project")
    media.sound_only(str(source), str(target))
    say(
        f"{source.name} is a video: kept its sound alone as {target.name}"
        + (f", which starts {late:.2f} s after the picture" if late > 0.005 else "")
    )
    return target.name


def lines_from(path: Path, clean: bool) -> list[timing.Line]:
    found = timing.parse(path.name, path.read_text(encoding="utf-8-sig"), clean)
    if not found:
        raise ValueError(f"no lyric lines in {path}")
    return found


def new_project(
    folder: Path,
    audio: Path,
    cover: Path,
    lyrics: Path | None = None,
    title: str = "",
    artist: str = "",
    clean: bool = True,
) -> Project:
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "project.json").exists():
        raise FileExistsError(
            f"{folder} already holds a project; change it with 'project set/lines'"
        )
    project = Project(folder, title=title or audio.stem, artist=artist, clean_tags=clean)
    project.audio = song_in(audio, folder)
    project.art = copy_in(cover, folder, "cover")
    project.duration = media.duration(project.path(project.audio))
    if lyrics:
        project.lines = lines_from(lyrics, clean)
    project.save(folder / "project.json")
    return project


def show(project: Project, file: Path) -> dict:
    notes = {note["n"]: note for note in project.notes}
    repaired = {e["n"]: e["repaired"] for e in project.letters if e.get("repaired")}
    default = render.Style().to_dict()
    rows = []
    for n, (t, text) in enumerate(project.lines, 1):
        row = {"n": n, "time": t, "text": text}
        if n in notes:
            row["note"] = notes[n]["kind"]
            if notes[n].get("heard"):
                row["heard"] = notes[n]["heard"]
        if n in repaired:
            row["letters"] = f"repaired ({repaired[n]})"
        rows.append(row)
    return {
        "project": str(file),
        "title": project.title,
        "artist": project.artist,
        "album": project.album,
        "released": project.released,
        "audio": project.path(project.audio),
        "cover": project.path(project.art),
        "video": project.path(project.video),
        "title_image": project.path(project.title_image),
        "title_top": project.path(project.title_top),
        "duration": project.duration,
        "clean_tags": project.clean_tags,
        "style": {k: v for k, v in project.style.to_dict().items() if v != default[k]},
        "lines": rows,
        "timed": sum(t is not None for t, _ in project.lines),
        "notes": len(project.notes),
        "output": project.output.id,
        "outputs": outputs(project),
    }


def show_text(data: dict) -> str:
    head = data["title"] + (f" - {data['artist']}" if data["artist"] else "")
    out = [
        (
            f"{head}  ({clock(data['duration'])}, {len(data['lines'])} lines, {data['timed']} timed,"
            f" {data['notes']} to check)"
        )
    ]
    if data["style"]:
        out.append("style: " + ", ".join(f"{k}={v}" for k, v in data["style"].items()))
    for row in data["lines"]:
        note = ""
        if "note" in row:
            note = f"   [{NOTE_TEXT.get(row['note'], row['note'])}"
            note += f": {row['heard']}]" if row.get("heard") else "]"
        if "letters" in row:
            note += f"   [letter times {row['letters']}]"
        out.append(f"{row['n']:3d}  {clock(row['time']):>9}  {row['text']}{note}")
    return "\n".join(out)


def truth(text: str) -> bool:
    lowered = text.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    raise Usage(f"not on or off: {text!r}")


def set_keys(project: Project, pairs: list[str]) -> list[str]:
    """Apply key=value pairs; the keys are TEXT_KEYS, clean_tags, video, title_image, title_top and
    the style's own keys."""
    style = project.style.to_dict()
    changed, given = [], []
    for pair in pairs:
        key, sep, value = pair.partition("=")
        key = key.strip()
        if not sep:
            raise Usage(f"not key=value: {pair!r}")
        if key in TEXT_KEYS:
            setattr(project, key, value)
        elif key == "clean_tags":
            project.clean_tags = truth(value)
        elif key == "video":
            given.append((key, video_file_given(value.strip())))
        elif key == "title_image":
            given.append((key, title_file_given(value.strip())))
        elif key == "title_top":
            given.append((key, picture_given(value.strip())))
        elif key in STYLE_KEYS:
            default = getattr(render.Style, key)
            try:
                style[key] = truth(value) if isinstance(default, bool) else type(default)(value)
            except ValueError:
                raise Usage(f"{key} takes a {type(default).__name__}: {value!r}") from None
        else:
            keys = ", ".join(
                (*TEXT_KEYS, "clean_tags", "video", "title_image", "title_top", *STYLE_KEYS)
            )
            raise Usage(f"unknown key {key!r}; keys: {keys}")
        changed.append(key)
    project.style = render.Style.from_dict(style)
    # Files last: a key refused above must not have cost a file.
    for key, source in given:
        stem = (
            video_stem(project) if key == "video" else key.replace("_image", "").replace("_", "-")
        )
        setattr(project, key, put_file(project, getattr(project, key), source, stem))
    return changed


def video_stem(project: Project) -> str:
    """The name, without suffix, for a new video of the current output: video for the first output,
    video-<id> for another, numbered when another output still uses that name."""
    mine = project.output
    used = {Path(o.video).stem for o in project.outputs if o is not mine and o.video}
    stem = base = "video" if mine is project.outputs[0] else f"video-{mine.id}"
    n = 1
    while stem in used:
        n += 1
        stem = f"{base}-{n}"
    return stem


def video_file_given(value: str) -> Path | None:
    """The file of `video=value`, checked; None for an empty value."""
    if not value:
        return None
    from . import overlay

    source = Path(value)
    if not source.is_file():
        raise FileNotFoundError(f"no file at {source}")
    try:
        overlay.length(str(source))
    except ValueError:
        raise Usage(f"not a video ffmpeg can read: {source}") from None
    return source


def title_file_given(value: str) -> Path | None:
    """The picture of `title_image=value`, checked; None for an empty value."""
    if not value:
        return None
    source = Path(value)
    if not source.is_file():
        raise FileNotFoundError(f"no file at {source}")
    if render.title_lettering(str(source), 10, 10, (0, 0, 0)) is None:
        raise Usage(f"not a picture with dark lettering: {source}")
    return source


def picture_given(value: str) -> Path | None:
    """The picture of `title_top=value`, checked; None for an empty value."""
    if not value:
        return None
    source = Path(value)
    if not source.is_file():
        raise FileNotFoundError(f"no file at {source}")
    if render.own_picture(str(source)) is None:
        raise Usage(f"not a picture: {source}")
    return source


def put_file(project: Project, listed: str, source: Path | None, stem: str) -> str:
    """`source` copied into the project folder as stem + its suffix; "" for none. Of the files
    already there only `listed`, the one it replaces, is written over, and only while nothing else
    in the project uses it: another file of that name gets the copy numbered."""
    if source is None:
        return ""
    old = project.folder / listed if listed else None
    if old and source.resolve() == old.resolve():
        return listed
    alone = old is not None and listed_files(project).count(listed) == 1
    suffix, n = source.suffix.lower(), 1
    target = project.folder / f"{stem}{suffix}"
    while target.exists():
        if target.resolve() == source.resolve():
            return target.name
        if alone and target == old:
            break
        n += 1
        target = project.folder / f"{stem}-{n}{suffix}"
    shutil.copyfile(source, target)
    return target.name


def free_file(project: Project, listed: str, stem: str, suffix: str) -> Path:
    """Where a new stem + suffix file goes: over `listed`, the file it replaces, while nothing else
    in the project uses it; else stem + suffix, or the first free numbered name. No other file in
    the folder is written over."""
    old = project.folder / listed if listed else None
    alone = old is not None and listed_files(project).count(listed) == 1
    target, n = project.folder / f"{stem}{suffix}", 1
    while target.exists() and not (alone and target == old):
        n += 1
        target = project.folder / f"{stem}-{n}{suffix}"
    return target


def listed_files(project: Project) -> list[str]:
    """The names of the project's files, once for each use."""
    names = [project.audio, project.art, project.title_image, project.title_top]
    for o in project.outputs:
        names += [o.video, *o.anim]
    return [name for name in names if name]


def delete_replaced(project: Project, before: list[str]) -> None:
    """After a save: the files listed before that nothing lists now, inside the project folder."""
    folder = project.folder.resolve()
    kept = {(folder / name).resolve() for name in listed_files(project)}
    kept.add(folder / "project.json")
    for name in before:
        path = (folder / name).resolve()
        if path.parent == folder and path not in kept and path.is_file():
            path.unlink()


def line_number(project: Project, text: str) -> int:
    try:
        n = int(text)
    except ValueError:
        raise Usage(f"not a line number: {text!r}") from None
    if not 1 <= n <= len(project.lines):
        raise Usage(f"line {n} does not exist; the project has {len(project.lines)} lines")
    return n


def line_range(project: Project, text: str | None) -> tuple[int, int]:
    """N or N-M as the first and last line; every line for None."""
    if text is None:
        return 1, len(project.lines)
    a, sep, b = text.partition("-")
    first = line_number(project, a)
    last = line_number(project, b) if sep else first
    if last < first:
        raise Usage(f"--range runs from the lower line: {text!r}")
    return first, last


def edit_lines(project: Project, args: argparse.Namespace) -> list[str]:
    """The line changes in a fixed order: replace the lines, then move all, then set single lines."""
    done = []
    if args.from_lyrics:
        project.lines = [
            (None, text) for _, text in lines_from(args.from_lyrics, project.clean_tags)
        ]
        project.notes = []
        done.append(f"lines from {args.from_lyrics.name}")
    if args.import_file:
        project.lines = lines_from(args.import_file, project.clean_tags)
        project.notes = []
        done.append(f"times from {args.import_file.name}")
    if args.import_file or args.from_lyrics:
        # Letter times hang on a line's number and text; after new lines, keep only those that fit.
        project.letters = [
            e
            for e in project.letters
            if 1 <= e.get("n", 0) <= len(project.lines)
            and project.lines[e["n"] - 1][1] == e.get("text")
        ]
    if args.shift:
        by = seconds(args.shift)
        first, last = line_range(project, args.range)
        project.lines = [
            (max(0.0, t + by), x) if t is not None and first <= n <= last else (t, x)
            for n, (t, x) in enumerate(project.lines, 1)
        ]
        which = "" if args.range is None else f" (lines {first}-{last})"
        done.append(f"shifted {by:+.2f} s{which}")
    elif args.range is not None:
        raise Usage("--range goes with --shift")
    for item in args.set or []:
        n, sep, value = item.partition("=")
        if not sep:
            raise Usage(f"--set takes N=TIME: {item!r}")
        k = line_number(project, n)
        t = None if value.strip() in ("", "-") else max(0.0, seconds(value))
        project.lines[k - 1] = (t, project.lines[k - 1][1])
        project.notes = [note for note in project.notes if note["n"] != k]
        done.append(f"line {k} at {clock(t)}")
    for item in args.text or []:
        n, sep, value = item.partition("=")
        if not sep:
            raise Usage(f"--text takes N=TEXT: {item!r}")
        k = line_number(project, n)
        project.lines[k - 1] = (project.lines[k - 1][0], value.strip())
        done.append(f"line {k} text")
    for item in args.letters or []:
        done.append(set_letters(project, item))
    if not done:
        raise Usage(
            "nothing to change: give --shift, --set, --text, --letters, --import or --from-lyrics"
        )
    return done


def set_letters(project: Project, item: str) -> str:
    """Line N's letter times typed by hand, kept with the line's text as it reads now, so they stop
    counting once the text changes (Project.letter_times)."""
    n, sep, value = item.partition("=")
    if not sep:
        raise Usage(f"--letters takes N=TIME,TIME,...: {item!r}")
    k = line_number(project, n)
    text = project.lines[k - 1][1]
    times = [seconds(x) for x in value.split(",") if x.strip()]
    if timing.letter_times(text, times) is None:
        marks = [ch for ch in text if not ch.isspace()]
        sung = sum(ch.isalnum() for ch in marks)
        counts = f"{len(marks)}" if sung == len(marks) else f"{len(marks)} or {sung}"
        raise Usage(
            f"line {k} takes {counts} times (letters and marks but spaces); got {len(times)}"
        )
    entry = {"n": k, "text": text, "times": times}
    project.letters = sorted(
        [e for e in project.letters if e.get("n") != k] + [entry], key=lambda e: e["n"]
    )
    return f"line {k} letters"


def srt_files(project: Project, folder: Path) -> dict:
    """The song's SRT on the 16:9 video's clock, and for an upright project the short's on its own,
    each named after its video."""
    from .server import video_file

    if not any(t is not None for t, _ in project.lines):
        raise ValueError("no line has a time yet")
    song = project.song()
    timed = tuple((t, text) for t, text in project.lines if t is not None)
    moved, video = render.padded(timed, song, project.style)
    folder.mkdir(parents=True, exist_ok=True)
    whole = folder / Path(video_file(project.title, render.Style())).with_suffix(".srt")
    whole.write_text(timing.to_srt(list(moved), video.duration), encoding="utf-8")
    out = {"srt": str(whole)}
    if render.is_upright(project.style):
        rows, length = tall.cues(project.style, song, project.lines)
        short = folder / Path(video_file(project.title, project.style, project.nth())).with_suffix(
            ".srt"
        )
        short.write_text(timing.srt(rows), encoding="utf-8")
        out |= {"short_srt": str(short), "short_length": round(length, 3)}
    return out


def video_name(project: Project) -> str:
    from .server import video_file

    return video_file(project.title, project.style, project.nth())


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def progress(phase: str, unit=clock):
    """A report function that writes a line to stderr every 5 percent."""
    last = [-1]

    def report(done: float, total: float, *_) -> None:
        share = int(done / total * 20) if total else 0
        if share != last[0]:
            last[0] = share
            say(f"{phase} {unit(done)} / {unit(total)} {share * 5}%")

    return report


def listening():
    """The report function for automatic timing: model download in MB, then the song in time."""
    shown = {
        "download": progress("download", lambda mb: f"{mb:.0f} MB"),
        "listen": progress("listen"),
    }

    def report(phase: str, done: float, total: float) -> None:
        if phase in shown:
            shown[phase](done, total)
        else:
            say(phase)

    return report


def hear(audio: str, model: str, clip: tuple[float, float] | None = None) -> tuple[list[dict], str]:
    """Words heard in the song and the model used: the largest from `model` down that fits."""
    if model not in auto.MODELS:
        raise Usage(f"unknown model {model!r}; models: {', '.join(auto.MODELS)}")
    if not importlib.util.find_spec("faster_whisper"):
        raise ValueError(
            "automatic timing needs the 'auto' extra: uv run --extra auto coverlyric ..."
            " or pip install 'coverlyric[auto]'"
        )
    picked = auto.fitting(model, media.commit_mb())
    if picked is None:
        raise auto.NoMemory("not enough free memory for even the smallest listening model")
    if picked != model:
        say(f"smaller {picked}")
    # The public models need no token; the plain download shows progress as the file grows.
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
    return auto.listen(
        audio, picked, listening(), smaller=lambda name: say(f"smaller {name}"), clip=clip
    )


def song_length(path: str) -> float | None:
    """The song's length for automatic timing, or None when ffmpeg cannot tell."""
    try:
        return media.duration(path)
    except (OSError, ValueError):
        return None


def auto_time(project: Project, model: str) -> dict:
    """Time the project's lyrics from its song: the lines get times and the unsure ones a note.
    Returns the model used and the seconds it took; the caller saves."""
    lyrics = [text for _, text in project.lines if text]
    if not lyrics:
        raise ValueError("the project has no lyrics; add them with 'project lines --from-lyrics'")
    started = time.monotonic()
    words, used = hear(project.path(project.audio), model)
    say("align")
    length = project.duration or song_length(project.path(project.audio))
    lines, notes = auto.align(lyrics, words, length)
    number = [n for n, (_, text) in enumerate(lines, 1) if text]
    project.lines = lines
    project.notes = [
        {"n": number[note["line"]], "kind": note["kind"], "heard": note["heard"]} for note in notes
    ]
    return {"model": used, "heard": len(words), "seconds": round(time.monotonic() - started, 1)}


def to_check(project: Project) -> dict:
    """The lines automatic timing was unsure of, by kind."""
    found = {kind: [] for kind in CHECK}
    for note in project.notes:
        if note["kind"] in found:
            t, text = project.lines[note["n"] - 1]
            found[note["kind"]].append({"n": note["n"], "time": t, "text": text})
    return found


def words_in(path: Path, start: float, end: float, model: str) -> dict:
    """Word timestamps for one stretch of a song file or of a project's song."""
    if path.is_dir() or path.suffix == ".json":
        project, _ = load(path)
        path = Path(project.path(project.audio))
    elif not path.is_file():
        raise FileNotFoundError(f"no file at {path}")
    if end <= start:
        raise Usage("--to must be after --from")
    words, used = hear(str(path), model, (start, end))
    inside = [
        {**w, "word": w["word"].strip()} for w in words if start - 0.5 <= w["start"] <= end + 0.5
    ]
    return {"audio": str(path), "from": start, "to": end, "model": used, "words": inside}


def style_from(text: str) -> dict:
    """Style keys from JSON text or a JSON file."""
    path = Path(text)
    try:
        data = json.loads(path.read_text(encoding="utf-8") if path.is_file() else text)
    except json.JSONDecodeError as e:
        raise Usage(f"--style is not JSON: {e}") from None
    if not isinstance(data, dict):
        raise Usage("--style takes a JSON object or a file holding one")
    if unknown := sorted(set(data) - set(STYLE_KEYS)):
        raise Usage(f"unknown style key {unknown[0]!r}; keys: {', '.join(STYLE_KEYS)}")
    return data


def make(args: argparse.Namespace) -> dict:
    """Project, timing, video and timing files together in OUT/<title>/."""
    from .server import safe_name

    style = style_from(args.style) if args.style else {}
    short = None
    if args.short:
        a, sep, b = args.short.partition(",")
        if not sep:
            raise Usage(f"--short takes FROM,TO: {args.short!r}")
        short = (seconds(a), seconds(b))
    pairs = [
        f"{key}={value}"
        for key in ("lead", "tail", "height", "fps")
        if (value := getattr(args, key)) is not None
    ]
    set_keys(Project(args.out), pairs)  # a wrong value stops before any folder is made
    folder = args.out / safe_name(args.title)
    project = new_project(
        folder,
        args.audio,
        args.cover,
        args.timing or args.lyrics,
        args.title,
        args.artist,
        not args.keep_tags,
    )
    file = folder / "project.json"
    project.style = render.Style.from_dict({**project.style.to_dict(), **style})
    set_keys(project, pairs)
    project.save(file)
    summary = {"folder": str(folder), "project": str(file)}
    took = {}
    if any(t is None for t, _ in project.lines):
        heard = auto_time(project, args.model)
        project.save(file)
        summary["model"] = heard["model"]
        took["auto"] = heard["seconds"]
    made = make_video(project, None)
    took["render"] = made.pop("seconds")
    if short:
        add_output(project, "short", None, "tall")
        project.style = replace(project.style, clip_from=short[0], clip_to=short[1])
        try:
            shorts = make_video(project, None)
        finally:
            # The Short is kept, failed or not; the 16:9 video stays the current output.
            project.current = project.outputs[0].id
            project.save(file)
        took["short"] = shorts.pop("seconds")
        summary["short"] = shorts
    check = to_check(project)
    sung = sum(1 for _, text in project.lines if text)
    return {
        **made,
        **summary,
        "sung": sung,
        "placed": sung - len(check["unplaced"]),
        **check,
        "seconds": took,
    }


def make_video(
    project: Project,
    out: Path | None,
    clip: tuple[float, float] | None = None,
    quick: bool = False,
    report=None,
) -> dict:
    """Render the project; a whole video gets its thumbnail and timing files beside it. `report`
    (done, total) is called as it goes; the default writes a line to stderr every 5 percent."""
    out = out or project.folder / video_name(project)
    out.parent.mkdir(parents=True, exist_ok=True)
    song = project.song()
    lines = project.preview_lines() if clip else tuple(timing.ready(project.lines))
    part = out.with_name(out.stem + ".making.mp4")
    found = jobs.doubts(project, lambda text: print(f"check {text}", file=sys.stderr, flush=True))
    started = time.monotonic()
    try:
        notice = render.render(
            part,
            lines,
            song,
            project.style,
            jobs.workers(),
            clip,
            report or progress("render"),
            quick,
            note=lambda text: print(f"memory {text}", file=sys.stderr, flush=True),
        )
        out = jobs.place(part, out)
    finally:
        part.unlink(missing_ok=True)
    result = {"video": str(out), "seconds": round(time.monotonic() - started, 1)}
    if notice:
        result["notice"] = notice
    if found:
        result["doubts"] = found
    if not clip:
        jobs.beside(out, project, lines, song)
        for kind in ("srt", "lrc", "png"):
            result[kind] = str(out.with_suffix(f".{kind}"))
    return result


def align_letters(
    project: Project, file: Path, start: str | None, end: str | None, stem: Path | None = None
) -> dict:
    """Align the letters of the lines starting in the part (an upright project's clip, else the
    whole song, unless --from and --to say) and save them into the project. `stem`, the song's
    vocals alone, spares the separation."""
    from . import align

    if why := align.missing():
        raise ValueError(why)
    song = project.song()
    first, last = tall.span(project.style, song) if render.is_upright(project.style) else (0, 0)
    first = seconds(start) if start else first
    last = seconds(end) if end else (last or song.duration)
    if stem and not stem.is_file():
        raise Usage(f"no such stem: {stem}")
    found = align.align(
        song.audio, project.lines, first, last, note=say, stem=str(stem) if stem else None
    )
    heard: list[tuple[float, str]] = []
    _, wrong = align.repaired(found, project.lines)
    if wrong and importlib.util.find_spec("faster_whisper"):
        # The heard words place the letters of a line the aligner got wrong better than an even spread.
        say(f"{len(wrong)} lines look wrong; listening for their words")
        words, _ = hear(song.audio, "small", (first, last))
        heard = [(w["start"], w["word"].strip()) for w in words]
    found, fixed = align.repaired(found, project.lines, heard)
    if fixed:
        say(f"repaired the letter times of {len(fixed)} lines: " + ", ".join(
            f"{e['n']} ({e['repaired']})" for e in fixed))  # fmt: skip
    project.letters = align.merged(project.letters, found)
    project.save(file)
    return {
        "aligned": [e["n"] for e in found],
        "repaired": [e["n"] for e in fixed],
        "from": first,
        "to": last,
    }


def kept_copy(file: Path, command: str = "check") -> Path:
    """A copy of the project file beside it, named for now, before a command rewrites timing a
    person may have set by hand: a wrong run then costs nothing."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    kept = file.with_name(f"{file.stem}.before-{command}-{stamp}{file.suffix}")
    k = 1
    while kept.exists():
        k += 1
        kept = file.with_name(f"{file.stem}.before-{command}-{stamp}-{k}{file.suffix}")
    shutil.copyfile(file, kept)
    return kept


def check_starts(
    project: Project,
    file: Path,
    start: str | None,
    end: str | None,
    stem: Path | None,
    write: bool = False,
) -> dict:
    """The line starts of the part (as for align) against one alignment of all its lines at once;
    flagged: the lines whose start is off by more than startcheck.OFF where the model is sure, and
    the repaired ones the stem says do not start there; unsure: the repaired ones it cannot judge;
    sure: the share of lines the model is sure of. With `write`, the lines move to the alignment
    (startcheck.placed) and the project is saved, the unsure ones noted for a look."""
    from . import align, startcheck

    if why := align.missing():
        raise ValueError(why)
    song = project.song()
    first, last = tall.span(project.style, song) if render.is_upright(project.style) else (0, 0)
    first = seconds(start) if start else first
    last = seconds(end) if end else (last or song.duration)
    if stem and not stem.is_file():
        raise Usage(f"no such stem: {stem}")
    args = (song.audio, project.lines, project.letters, first, last, str(stem) if stem else None)
    if not write:
        rows = startcheck.check(*args, note=say)
        result = {}
    else:
        found = startcheck.hear(*args, note=say)
        if found is None:
            raise ValueError("no letters to align in that part")
        rows = startcheck.judge(found)
        done = startcheck.placed(found, rows, project.lines)
        project.lines = done.lines
        project.letters = align.merged(project.letters, done.letters)
        checked = {r.n for r in rows}
        project.notes = [
            n for n in project.notes if not (n.get("kind") == "unsure" and n.get("n") in checked)
        ] + [{"n": n, "kind": "unsure", "heard": why} for n, why in sorted(done.unsure.items())]
        kept = kept_copy(file)
        project.save(file)
        result = {
            "moved": done.moved,
            "unsure": done.unsure,
            "kept_lead": done.lead,
            "previous": str(kept),
        }
    lead = next((r.lead for r in rows if r.lead), 0.0)
    return {
        "checked": len(rows),
        "flagged": [r.n for r in rows if r.flagged],
        "sure": round(sum(r.sure for r in rows) / len(rows), 2) if rows else 0.0,
        "lead": lead,
        "from": first,
        "to": last,
        "unsure": {r.n: r.doubt for r in rows if r.doubt},
        **result,
        "lines": [
            {
                "n": r.n,
                "start": r.start,
                "aligned": r.aligned,
                "off": round(r.off, 3),
                "score": r.score,
                "flagged": r.flagged,
                "stem": r.wrong or r.doubt,
                "edge": r.edge,
                "text": r.text,
            }
            for r in rows
        ],
    }


def retake(
    project: Project,
    file: Path,
    take: Path,
    stem: Path | None,
    old_stem: Path | None,
    write: bool = False,
) -> dict:
    """The project's line and letter times on another recording of its song (retake.settle). With
    `write`, that recording is copied in beside the old song and becomes the project's, the lines and
    letters move, and those the aligner did not confirm are noted for a look. What the outputs set in
    song seconds is not moved, only listed with where it falls now."""
    from . import align, startcheck
    from . import retake as carry

    if why := align.missing():
        raise ValueError(why)
    for given in (take, stem, old_stem):
        if given and not given.is_file():
            raise Usage(f"no file at {given}")
    if media.recording(str(take)) is not None:
        raise Usage(f"{take.name} is a video; give its sound as a file of its own")
    song = project.song()
    length = media.duration(str(take))
    voices = []
    for name, sound, given, end in (
        ("the old take", song.audio, old_stem, song.duration),
        ("the new take", str(take), stem, length),
    ):
        if given:
            voices.append((media.samples(str(given), align.RATE)[:, 0], align.RATE))
        else:
            say(f"separating the vocals of {name}")
            voices.append(align.vocals(sound, 0.0, end))
    moves = carry.shifts(project.lines, project.letters, *voices)
    lines, letters = carry.shifted(project.lines, project.letters, moves)
    with tempfile.TemporaryDirectory() as folder:
        if not stem:
            stem = Path(folder) / "vocals.wav"
            media.save_wav(str(stem), *voices[1])
        heard = startcheck.hear(str(take), lines, letters, 0.0, length, str(stem), note=say)
    if heard is None:
        raise ValueError("no letters to align")
    done = carry.settle(lines, letters, moves, heard, length)
    result = {
        "retaken": len(done.rows),
        "unsure": done.unsure,
        "to_set": song_times(project, done.rows),
        "lines": done.rows,
    }
    if not write:
        return result
    target = free_file(project, "", "song", take.suffix.lower())
    shutil.copyfile(take, target)
    project.audio, project.duration = target.name, length
    project.lines, project.letters = done.lines, done.letters
    project.notes = [{"n": n, "kind": "unsure", "heard": why} for n, why in done.unsure.items()]
    kept = kept_copy(file, "retake")
    try:
        project.save(file)
    except BaseException:
        target.unlink()
        raise
    return {**result, "song": target.name, "previous": str(kept)}


def song_times(project: Project, rows: list[dict]) -> list[str]:
    """What the outputs set in seconds of the song, with where each falls on the new take."""
    from .retake import moved_time

    out = []
    for o in project.outputs:
        for key in ("clip_from", "clip_to", "outro_title"):
            if (t := getattr(o.style, key)) > 0:
                out.append(f"{o.id}: {key}={t:g}, now about {moved_time(t, rows):g}")
        for part in o.parts:
            a, b = (moved_time(part[key], rows) for key in ("from", "to"))
            out.append(
                f"{o.id}: part {part['name']} {part['from']:g}-{part['to']:g}, now about {a:g}-{b:g}"
            )
        if o.video:
            out.append(f"{o.id}: video_offset={o.style.video_offset:g}, a video over the old take")
    return out


def loop_sections(project: Project, file: Path, length: float, apply: int | None) -> dict:
    """The loop sections of the song; with `apply`, the project becomes a looping Short of one."""
    from . import align, sections

    if why := align.missing(("librosa",)):
        raise ValueError(why)
    lines = tuple(timing.ready(project.lines))
    song = project.song()
    found = sections.sections(lines, sections.grid(song.audio), song.duration, length)
    if not found:
        raise ValueError("no section of that length fits the song")
    if apply is not None:
        pick = next((s for s in found if s["n"] == apply), None)
        if pick is None:
            raise Usage(f"no section {apply}; there are {len(found)}")
        shape = project.style.shape if render.is_upright(project.style) else "tall"
        project.style = replace(
            tall.shorts(project.style, shape), clip_from=pick["from"], clip_to=pick["to"], loop=True
        )
        project.save(file)
    return {"sections": found, "applied": apply}


OUTPUT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


def use(project: Project, output: str | None) -> None:
    """Work on `output` for this command, the current one when None; the saved current one stays."""
    if output is not None and output not in {o.id for o in project.outputs}:
        ids = ", ".join(o.id for o in project.outputs)
        raise Usage(f"no output {output!r}; the project has {ids}")
    project.chosen = output


def outputs(project: Project) -> list[dict]:
    """Each output: id, shape, the clip of an upright one, its video's file name, and which is current."""
    keep = project.chosen
    rows = []
    for o in project.outputs:
        project.chosen = o.id
        row = {"id": o.id, "shape": o.style.shape, "file": video_name(project)}
        if render.is_upright(o.style):
            row["clip"] = [o.style.clip_from, o.style.clip_to]
        row["current"] = o.id == project.current
        rows.append(row)
    project.chosen = keep
    return rows


def add_output(project: Project, new: str, source: str | None, shape: str | None) -> Output:
    """A new output copied from `source` (the current one by default) with its shape changed; an
    upright shape from a 16:9 one starts from the Shorts defaults, as chorus --apply does."""
    if not OUTPUT_ID.fullmatch(new):
        raise Usage(f"an output id is lowercase letters, digits and -: {new!r}")
    if new in {o.id for o in project.outputs}:
        raise Usage(f"the project already has an output {new!r}")
    use(project, source)
    base = project.output
    style = base.style
    if shape and shape != style.shape:
        if shape == "wide":
            style = replace(style, shape="wide", fps=render.Style().fps)
        elif render.is_upright(style):
            style = replace(style, shape=shape)
        else:
            style = tall.shorts(style, shape)
    made = Output(new, style, list(base.anim), base.video)
    project.outputs.append(made)
    project.current, project.chosen = new, None
    return made


def import_output(project: Project, file: Path, other: Path) -> dict:
    """Another project's current output as a new one here, when both have the same lines."""
    given, given_file = load(other)
    if given_file.resolve() == file.resolve():
        raise Usage("a project cannot be imported into itself")
    if differ := join.differences(project, given):
        raise Usage(
            "the lines differ, so nothing was imported; make them the same first\n"
            + "\n".join(differ)
        )
    kept = join.not_imported(project, given)
    made = join.take(project, given)
    project.save(file)
    return {"outputs": outputs(project), "imported": made.id, "not_imported": kept}


def output_command(project: Project, file: Path, args: argparse.Namespace) -> dict:
    if args.do == "list":
        return {"outputs": outputs(project)}
    if args.do == "show":
        use(project, args.id)
        return show(project, file)
    if args.do == "import":
        return import_output(project, file, args.other)
    if args.do == "add":
        add_output(project, args.id, args.source, args.shape)
    elif args.do == "use":
        use(project, args.id)
        project.current, project.chosen = args.id, None
    elif args.do == "remove":
        use(project, args.id)
        if len(project.outputs) == 1:
            raise Usage("the last output cannot be removed")
        project.outputs.remove(project.output)
        project.chosen = None
        if project.current == args.id:
            project.current = project.outputs[0].id
    project.save(file)
    return {"outputs": outputs(project)}


def add_commands(sub) -> None:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="answer with one JSON object")
    which = argparse.ArgumentParser(add_help=False)
    which.add_argument(
        "--output", metavar="ID", help="the output to work on (default: the current one)"
    )

    r = sub.add_parser("render", parents=[common, which], help="render a project to an mp4")
    r.add_argument("project", type=Path, help="project folder or its project.json")
    r.add_argument("--out", type=Path, help="the mp4 (default: <title>.mp4 in the project folder)")
    r.add_argument("--clip", help="only from START to END, e.g. 1:00,1:10")
    r.add_argument("--quick", action="store_true", help="small and at half the frame rate")

    s = sub.add_parser("still", parents=[common, which], help="one frame of a project as a PNG")
    s.add_argument("project", type=Path)
    s.add_argument("--at", default="0", help="time, e.g. 72.4 or 1:12.4")
    s.add_argument("--out", type=Path, help="the PNG (default: still.png in the project folder)")

    c = sub.add_parser(
        "chorus",
        parents=[common, which],
        help="the most repeated block of lines, as a Short's part",
    )
    c.add_argument("project", type=Path)
    c.add_argument("--length", type=float, default=30, help="seconds (15, 30, 60, ...)")
    c.add_argument("--apply", action="store_true", help="make the project a Short of that part")

    al = sub.add_parser(
        "align", parents=[common, which], help="when each letter is sung, for highlight=letter"
    )
    al.add_argument("project", type=Path)
    al.add_argument("--from", dest="start", help="first line start, e.g. 1:35 (default: the part)")
    al.add_argument("--to", dest="end", help="last line start (default: the part's end)")
    al.add_argument("--stem", type=Path, help="the song's vocals alone (default: separated here)")

    ch = sub.add_parser(
        "check",
        parents=[common, which],
        help="line starts against one alignment of all lines at once; exit 4 if any is off",
    )
    ch.add_argument("project", type=Path)
    ch.add_argument("--from", dest="start", help="first line start, e.g. 1:35 (default: the part)")
    ch.add_argument("--to", dest="end", help="last line start (default: the part's end)")
    ch.add_argument("--stem", type=Path, help="the song's vocals alone (default: separated here)")
    ch.add_argument(
        "--write",
        action="store_true",
        help="move the lines to the alignment and save; unsure lines are noted for a look",
    )

    rt = sub.add_parser(
        "retake",
        parents=[common],
        help="the line and letter times on another recording of the song",
    )
    rt.add_argument("project", type=Path)
    rt.add_argument("take", type=Path, metavar="song", help="the new recording")
    rt.add_argument("--stem", type=Path, help="its vocals alone (default: separated here)")
    rt.add_argument("--old-stem", type=Path, help="the vocals alone of the project's song")
    rt.add_argument(
        "--write",
        action="store_true",
        help="make it the project's song and move the lines; unsure lines are noted for a look",
    )

    se = sub.add_parser(
        "sections", parents=[common, which], help="loop sections a whole number of bars long"
    )
    se.add_argument("project", type=Path)
    se.add_argument("--length", type=float, default=30, help="seconds (15, 30, 60, ...)")
    se.add_argument("--apply", type=int, metavar="N", help="make the project a Short of section N")

    p = sub.add_parser("project", help="make, look at and change a project")
    ps = p.add_subparsers(dest="action", required=True)
    new = ps.add_parser(
        "new", parents=[common], help="a project folder from a song, cover and lyrics"
    )
    new.add_argument("folder", type=Path)
    new.add_argument("--audio", type=Path, required=True)
    new.add_argument("--cover", type=Path, required=True)
    new.add_argument("--lyrics", type=Path, help="text, SRT, LRC or VTT")
    new.add_argument("--title", default="")
    new.add_argument("--artist", default="")
    new.add_argument("--keep-tags", action="store_true", help="keep [..] marks and # lines")
    look = ps.add_parser(
        "show", parents=[common, which], help="title, style and every line with its time"
    )
    look.add_argument("project", type=Path)
    keys = ps.add_parser(
        "set",
        parents=[common, which],
        help="change title, artist, album, released, the video or style keys",
    )
    keys.add_argument("project", type=Path)
    keys.add_argument("pairs", nargs="+", metavar="KEY=VALUE")
    lines = ps.add_parser("lines", parents=[common], help="change line times or text")
    lines.add_argument("project", type=Path)
    lines.add_argument("--shift", help="move every timed line, e.g. -0.3")
    lines.add_argument("--range", metavar="N[-M]", help="--shift only line N, or lines N to M")
    lines.add_argument("--set", action="append", metavar="N=TIME", help="line N starts at TIME")
    lines.add_argument("--text", action="append", metavar="N=TEXT", help="line N reads TEXT")
    lines.add_argument(
        "--import", dest="import_file", type=Path, help="lines and times from SRT/LRC/VTT"
    )
    lines.add_argument("--from-lyrics", type=Path, help="new lines from a text file, without times")
    lines.add_argument(
        "--letters",
        action="append",
        metavar="N=T,T,...",
        help="line N's letter times: one per letter but spaces, or one per letter and digit",
    )

    sr = sub.add_parser(
        "srt",
        parents=[common, which],
        help="the song's SRT, and the short's on its own clock for an upright project",
    )
    sr.add_argument("project", type=Path)
    sr.add_argument("--out", type=Path, help="the folder (default: the project folder)")

    o = sub.add_parser(
        "output", help="the videos made from the song: list, show, add, import, use, remove"
    )
    does = o.add_subparsers(dest="do", required=True)
    for do, what in (("list", "every output"), ("show", "one output's style and lines")):
        cmd = does.add_parser(do, parents=[common], help=what)
        cmd.add_argument("project", type=Path)
        if do == "show":
            cmd.add_argument("id", nargs="?", help="default: the current output")
    add = does.add_parser("add", parents=[common], help="a new output, copied from another one")
    add.add_argument("project", type=Path)
    add.add_argument("id", help="lowercase letters, digits and -, e.g. short-2")
    add.add_argument("--from", dest="source", metavar="ID", help="default: the current output")
    add.add_argument("--shape", choices=("wide", *render.UPRIGHT))
    bring = does.add_parser(
        "import", parents=[common], help="add another project's video of the same song as an output"
    )
    bring.add_argument("project", type=Path)
    bring.add_argument("other", type=Path, help="the other project's folder or its project.json")
    for do, what in (("use", "make an output the current one"), ("remove", "remove an output")):
        cmd = does.add_parser(do, parents=[common], help=what)
        cmd.add_argument("project", type=Path)
        cmd.add_argument("id")

    strict = argparse.ArgumentParser(add_help=False)
    strict.add_argument(
        "--strict", action="store_true", help="exit 4 when lines were not found or are doubtful"
    )
    model = argparse.ArgumentParser(add_help=False)
    model.add_argument("--model", default="small", choices=tuple(auto.MODELS))

    a = sub.add_parser(
        "auto", parents=[common, strict, model], help="time a project's lyrics from its song"
    )
    a.add_argument("project", type=Path)
    a.add_argument("--apply", action="store_true", help="save the times into the project")

    w = sub.add_parser("words", parents=[common, model], help="the words heard in one stretch")
    w.add_argument("audio", type=Path, help="a song file, or a project folder for its song")
    w.add_argument("--from", dest="start", required=True, help="e.g. 1:10")
    w.add_argument("--to", dest="end", required=True, help="e.g. 1:20")

    m = sub.add_parser(
        "make", parents=[common, strict, model], help="a project, its timing and the video at once"
    )
    m.add_argument("--audio", type=Path, required=True)
    m.add_argument("--cover", type=Path, required=True)
    given = m.add_mutually_exclusive_group(required=True)
    given.add_argument("--lyrics", type=Path, help="lyrics text, timed by listening to the song")
    given.add_argument("--timing", type=Path, help="lines with times (SRT, LRC or VTT)")
    m.add_argument("--title", required=True, help="also the folder and file name")
    m.add_argument("--artist", default="")
    m.add_argument("--lead", help="seconds of silence before the song")
    m.add_argument("--tail", help="seconds of silence after the song")
    m.add_argument("--height", help="1080 or 720")
    m.add_argument("--fps", help="24 or 30")
    m.add_argument("--style", help="style keys as JSON, or a JSON file")
    m.add_argument(
        "--short", metavar="FROM,TO", help="also a 9:16 Short of that part, e.g. 1:00,1:30"
    )
    m.add_argument("--keep-tags", action="store_true", help="keep [..] marks and # lines")
    m.add_argument("--out", type=Path, required=True, help="the song's folder is made in here")


def run(args: argparse.Namespace) -> dict:
    if args.command == "make":
        return make(args)
    if args.command == "output":
        project, file = load(args.project)
        return output_command(project, file, args)
    if args.command == "words":
        return words_in(args.audio, seconds(args.start), seconds(args.end), args.model)
    if args.command == "auto":
        project, file = load(args.project, getattr(args, "output", None))
        heard = auto_time(project, args.model)
        if args.apply:
            project.save(file)
        return {**show(project, file), **heard, **to_check(project), "applied": args.apply}
    if args.command == "render":
        project, _ = load(args.project, getattr(args, "output", None))
        clip = None
        if args.clip:
            a, sep, b = args.clip.partition(",")
            if not sep:
                raise Usage(f"--clip takes START,END: {args.clip!r}")
            clip = (seconds(a), seconds(b))
        return make_video(project, args.out, clip, args.quick)
    if args.command == "chorus":
        project, file = load(args.project, getattr(args, "output", None))
        found = tall.chorus(tuple(project.lines), project.duration, args.length)
        if found is None:
            raise ValueError("no line comes back, so there is no chorus to find")
        if args.apply:
            shape = project.style.shape if render.is_upright(project.style) else "tall"
            project.style = replace(
                tall.shorts(project.style, shape), clip_from=found[0], clip_to=found[1]
            )
            project.save(file)
        return {"from": found[0], "to": found[1], "applied": args.apply}
    if args.command == "align":
        project, file = load(args.project, getattr(args, "output", None))
        return align_letters(project, file, args.start, args.end, args.stem)
    if args.command == "check":
        project, file = load(args.project, getattr(args, "output", None))
        return check_starts(project, file, args.start, args.end, args.stem, args.write)
    if args.command == "retake":
        project, file = load(args.project)
        return retake(project, file, args.take, args.stem, args.old_stem, args.write)
    if args.command == "sections":
        project, file = load(args.project, getattr(args, "output", None))
        return loop_sections(project, file, args.length, args.apply)
    if args.command == "srt":
        project, _ = load(args.project, getattr(args, "output", None))
        return srt_files(project, args.out or project.folder)
    if args.command == "still":
        project, _ = load(args.project, getattr(args, "output", None))
        out = args.out or project.folder / "still.png"
        at = seconds(args.at)
        frame = render.frame(at, project.preview_lines(), project.song(), project.style)
        frame.save(out)
        return {"still": str(out), "at": at}
    if args.action == "new":
        project = new_project(
            args.folder,
            args.audio,
            args.cover,
            args.lyrics,
            args.title,
            args.artist,
            not args.keep_tags,
        )
        return show(project, args.folder / "project.json")
    project, file = load(args.project, getattr(args, "output", None))
    if args.action == "set":
        before = listed_files(project)
        changed = set_keys(project, args.pairs)
        project.save(file)
        delete_replaced(project, before)
        return {**show(project, file), "changed": changed}
    if args.action == "lines":
        changed = edit_lines(project, args)
        project.save(file)
        return {**show(project, file), "changed": changed}
    return show(project, file)


def text(result: dict) -> str:
    if "sections" in result:
        return "\n".join(
            f"{s['n']}. {clock(s['from'])} - {clock(s['to'])}  {s['bars']} bars  {s['score']:+.1f}"
            f"  {s['text']}"
            for s in result["sections"]
        )
    if "checked" in result:
        rows = [
            f"{r['n']:3d} {clock(r['start'])} aligned {clock(r['aligned'])} {r['off']:+6.2f}"
            f" score {r['score']:.2f}{'  OFF' if r['flagged'] else '  LOOK' if r['stem'] else ''}"
            f"{' (' + r['stem'] + ')' if r['stem'] else ''}"
            f"{'  edge' if r['edge'] else ''}  {r['text']}"
            for r in result["lines"]
        ]
        flagged = ", ".join(map(str, result["flagged"])) or "none"
        sure = result.get("sure", 1.0)
        tail = [
            f"sure of {sure:.0%} of the lines"
            + (" (weak: check the rest by ear)" if sure < 0.5 else "")
        ]
        if result.get("lead"):
            tail.append(
                f"lines without letters lead their singing by {result['lead']:.2f} s; not off"
            )
        if "moved" in result:
            unsure = ", ".join(f"{n} ({why})" for n, why in result["unsure"].items()) or "none"
            tail.append(
                f"moved {len(result['moved'])} lines, {result['kept_lead']:.2f} s before the first"
                f" letter; unsure: {unsure}"
            )
        elif result["unsure"]:
            look = ", ".join(map(str, result["unsure"]))
            tail.append(f"spread by align, not heard, and the stem cannot tell; look at: {look}")
        if "previous" in result:
            tail.append(f"the project before this run: {result['previous']}")
        tail.append(f"checked {result['checked']} lines; off: {flagged}")
        return "\n".join([*rows, *tail])
    if "retaken" in result:
        from .retake import worst_first

        rows = [
            f"{r['n']:3d} {clock(r['from'])} -> {clock(r['start'])}  shift {r['lag']:+.2f}"
            f" match {r['match']:.2f}  {r['text']}"
            + (f"  UNSURE {r['unsure']}" if r["unsure"] else "")
            for r in result["lines"]
        ]
        tail = [f"set by hand: {given}" for given in result["to_set"]]
        if "song" in result:
            tail.append(f"the project's song is now {result['song']}")
            tail.append(f"the project before this run: {result['previous']}")
        unsure = ", ".join(map(str, worst_first(result["lines"]))) or "none"
        tail.append(f"{result['retaken']} lines; unsure, worst first: {unsure}")
        return "\n".join([*rows, *tail])
    if "words" in result:
        return "\n".join(f"{clock(w['start'])}  {w['word']}" for w in result["words"])
    if "timed" in result:
        said = show_text(result)
        return "\n".join(result.get("changed", [])) + ("\n" if result.get("changed") else "") + said
    if result.get("doubts"):
        result = {**result, "doubts": ", ".join(str(row["n"]) for row in result["doubts"])}
    return "\n".join(f"{k}: {v}" for k, v in result.items())


def main(args: argparse.Namespace) -> int:
    """Run one command; print the answer and return the exit code."""
    try:
        result = run(args)
    except Usage as e:
        return fail(args, str(e), 2)
    except auto.NoMemory as e:
        return fail(args, str(e), 3)
    except Exception as e:  # noqa: BLE001 - the command line says what failed, and how
        code = 3 if jobs.failure(e) == jobs.MEMORY_ERROR else 1
        return fail(args, jobs.failure(e), code)
    print(json.dumps(result, ensure_ascii=False) if args.json else text(result), flush=True)
    if getattr(args, "strict", False) and any(result.get(kind) for kind in CHECK):
        return 4
    if args.command == "check" and result["flagged"] and "moved" not in result:
        return 4
    return 0


def fail(args: argparse.Namespace, message: str, code: int) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"error": message, "exit": code}, ensure_ascii=False), flush=True)
    print(f"error: {message}", file=sys.stderr, flush=True)
    return code
