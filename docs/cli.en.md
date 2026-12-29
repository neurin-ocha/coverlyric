# Command line

[한국어](cli.md) · [Back](../README.en.md)

To just use the program, install it with the setup in the [README](../README.en.md#install). This
page is for running it from source and for the commands that make a video without the page.

## Run from source

With [uv](https://docs.astral.sh/uv/) and git, get the repository and run it from its folder. `uv`
installs Python and the packages the first time.

```sh
git clone https://github.com/neurin-ocha/coverlyric
cd coverlyric
uv run coverlyric
```

Make a project folder from the demo song and draw one frame:

```sh
uv run coverlyric project new demo-song --audio src/coverlyric/demo/tone.wav --cover src/coverlyric/demo/cover.png --title "데모 노래"
uv run coverlyric still demo-song --at 7
```

The tests run with `uv run pytest`.

Two tools are for changes to the drawing code. `uv run python tools/frames.py compare [REF]` draws a
fixed set of frames of every look and effect with REF (default `origin/main`) and with the working
folder, and lists each frame that differs with its count of differing pixels; a change that should
leave the picture as it was lists none. `uv run python tools/bench.py [PROJECT] [--look NAME]` prints
how many milliseconds a frame takes and the functions that take the most.

## The page

```sh
uv run coverlyric                         # open the page (default)
uv run coverlyric app --home <folder>     # keep work and videos in <folder>
uv run coverlyric app --port 8765 --no-browser
uv run coverlyric app <project>           # open the page on that project folder
```

`app <project>` opens the page on that folder's `project.json`. The page keeps its own files in
`.cache/page/` and saves videos in the project folder; starting over and the demo are not offered
there. When a command or another window changes `project.json`, the page reads it when its window
gets the focus back or saves, and puts its own changes back on top. A field both sides changed is
named, and the user chooses. Nothing asks the server in between (0 calls a minute).

## Everything at once

```sh
uv run --extra auto coverlyric make --audio song.mp3 --cover cover.png --lyrics lyrics.txt --title "Title" --out videos
```

One folder, `videos/Title/`, gets copies of the song and cover, `project.json`, `Title.mp4`, `.srt`,
`.lrc` and `.png`. The lyrics are timed by listening to the song. With subtitles that already have
times, use `--timing <subtitles>` in place of `--lyrics`; then nothing is listened to.

| Option | Means |
|---|---|
| `--artist ..` | the artist |
| `--lead 1` / `--tail 2` | seconds of silence before and after the song in the video |
| `--height 720` / `--fps 30` | picture height (1080, 720) and frames per second (24, 30) |
| `--style <JSON or file>` | look settings, e.g. `'{"fade": false}'` |
| `--short 1:00,1:30` | also a 9:16 Short of that part, as a second output (`short`), rendered after the 16:9 video |
| `--model small` | the listening model (`small`, `base`, `tiny`); a smaller one is used when memory is short |
| `--keep-tags` | keep square-bracket marks and `#` lines |
| `--strict` | exit code 4 when a line was not found or needs a check |

At the end it prints a summary: the file paths, the number of lyric lines (`sung`), the lines found
by listening (`placed`), the number and time of each line not found and put between its neighbours
(`unplaced`) and of each line within 1 s of the one before (`doubtful`), the model used and the
seconds each step took.

Automatic timing needs the `auto` extra (faster-whisper). `uv run --extra auto` installs it the first
time, and the listening model is downloaded the first time it is used (`small` about 460 MB). The
song is listened to on this computer only.

## Making a video from a project folder

A project is one folder: `project.json`, the song (`song.*`) and the cover (`cover.*`). The video
and its `.srt`, `.lrc` and `.png` thumbnail are saved in the same folder. Where a command takes
`<project>`, give the folder or its `project.json`.

| Command | Does |
|---|---|
| `project new <folder> --audio <song> --cover <cover> [--lyrics <file>] [--title ..] [--artist ..] [--keep-tags]` | Copies the song and cover into a new project. Given a video as the song (a phone's screen recording, say), it keeps only the sound, from the sound's own start, as `song.flac`, and says how late the sound started after the picture. Lyrics as text, SRT, LRC or VTT. `--keep-tags` keeps square-bracket marks and `#` lines. |
| `project show <project>` | Title, the look settings that differ from the default, each line with number, time and text, and the lines to check. |
| `project set <project> key=value ...` | `title`, `artist`, `album`, `released` (the player's date on the cover), `clean_tags` and the look settings (`lead`, `tail`, `height`, `fps`, `fade`, `band`, ...). An unknown key is refused with the list of keys. An upright video is `shape=tall` (9:16), `square` (1:1) or `portrait` (4:5) with `fps=30 lyric_edge=outline`, its part `clip_from=42 clip_to=72` (seconds, `clip_to=0` for the end), `loop=true` joins its end to its start (`loop_lead=3` seconds, or `loop_lead_line=true` for the line before, ends it with the song just before the part), and the bands are `bars=true bars_colour=#000000 bars_height=0.12 bars_top=.. bars_bottom=.. bars_size=48`, the turning CD behind the lyrics `upright_look=disc` (worn with `disc_wear=worn`; with the part's sound, from `0` (off, the default) to `1`: the cover's warm and cool colours glowing behind it, brighter as the part gets louder, `disc_glow=0.1`, a rainbow sheen over its print, brighter as it gets louder, `disc_rainbow=0.4`, and the CD tipping and bouncing on the beat, `disc_shake=0.5`; the glow spread over the whole frame, fading past the CD's rim over 0.35 of its radius times `glow_reach=2`, its colour lifted towards warm white `glow_lift=0.4` (0 to 1), or a colour of its own `glow_colour=#ffd9a0`; `disc_ease=false` so a loop's CD does not ease back to its first pose at the end, and `shake_scale=part` to measure the beats against the part itself rather than the whole song), the upright backdrop darker towards its corners `upright_vignette=0.35` (0 to 1), the title over the CD drawn from the project's `title_image` (lettering) `title_image_px=150` (height in px, 0 keeps the text), the artist line's font `artist_font=<font file>`, a soft dark field under the line sung and the next one `scrim=0.3` (0 to 1), the lines still to come dimmer, so the next punchline is not read before it is sung, `ahead_dim=0.5` (0 to 1, the default 0 is as before; the 16:9 panel's lines below the one sung and an upright video's next line), the line before scrolling up faster than the new one comes, gone within 0.4 of the move and keeping its letters lit till then `line_change=clean` (default `move`), and lighting the letter being sung `highlight=letter` (a word in Latin letters is lit whole, from its first letter to the next word, and so is the Latin part of a word joined to Hangul, as Sexy in Sexy하고; Hangul a syllable at a time). On the 16:9 case and disc looks the line being sung starts grey and fills to the lyric colour instead: `highlight=letter` a letter at a time at its letter times (spread from the line's start when it has none), `word` each space-delimited word whole at its first letter's time, `band` the whole line as soon as the band is on it. With bands, a big caption of one or two rows in a top band 150 px taller is `hook="first row|second row"` (in place of `bars_top`), its words in yellow `hook_hi="word,more words"`, and `crop_top=90` cuts that many px off the top of the picture; the bottom band then is 150 px shorter and `crop_top` px taller, with `bars_bottom` drawn in it. How long a loop's end blends into its start, for the picture, the sound and the subtitles, is `loop_blend=0.5` (seconds, equal-power, at least 0.05). The 16:9 player look is `layout=player`. Bars moving with the music while nobody sings (an empty line): `interlude=bars` (default `none`; 16:9 case and disc). `interlude_edges=true` also puts that look over the intro until the list rises, when the intro is long enough for it (no title in the panel then), and, without an end title, after an empty last line to the end. The title in the panel from the first frame until the list rises onto the first line: `opening_hold=true`, left out when the list rises sooner than `opening_hold_least=2` seconds (`0`: always shown). The title card back at the end: `outro_title=214` (seconds into the song): the list fades out, the panel stays empty for `outro_gap=0.5` seconds, then the title comes in over `outro_fade=1.5` seconds; with `outro_keep=true` the list stays through the outro (the interlude look on its empty last line) and is gone `outro_gap` before `outro_title`, fading over `outro_fade` too. On the 16:9 case look with its CD, `disc_glow`, `disc_rainbow` and `disc_shake` (with `glow_reach`, `glow_lift`, `glow_colour`) and `disc_wear=worn` work as on the upright disc, following the whole song, the glow going with the CD as it slides out (a tilted case, `tilt`, keeps them off); `backdrop_lift=0.85` (0 to 1, default `0`) brightens the backdrop as the song gets louder. The band's move onto a line with letter times centred that many seconds before its first letter: `letter_lead=0.2` (16:9 case and disc; never centred sooner than 0.07 s after the line before has its last letter; the default `0` centres it on the line's start), so the project can keep the times the lines are really sung. How much the case's plastic softens and greys what shows through it: `case_haze=0.15` (the default; `0` is clear, and a tilted case is always clear). A title lettered by hand in place of the typed one in a long intro: `title_image=<picture>` (dark lettering on white or on clear, copied in as `title.png` and so on; `title_image=` drops it). On the 16:9 looks `title_colours=own` shows that picture as it is, in its own colours, as the whole title card at the start and the end (at most half the panel's height; the artist is then whatever the picture holds); the default `ink` draws its dark lettering in the lyric colour over the typed artist. Lettering in its own colours at the top of a 16:9 frame in place of the typed title: `title_top=<picture>` (copied in as `title-top.png` and so on, cut to its drawn part and no wider than the title's area; `title_top=` drops it). The full-frame card of `intro` keeps the typed title and artist. Lyrics over a video in place of the cover: `video=<video file>` (copied into the project folder as `video.mp4` and so on; `video=` drops it), `video_offset=-1.5` (seconds) moves its start, a shorter video `video_end=loop` or `hold`, its own sound `video_sound=true`, the text `video_ink=#ffffff video_lit=#ffd23f video_edge=shadow` (or `none`), a band `video_band=paper` (`none`, `dark`) with `video_band_alpha=0.85`, the place `video_text=bottom` (or `middle`, or `low`: lower, where a Short's caption can cover it). |
| `chorus <project> [--length 30] [--apply]` | The block of lines repeated most, as a Short's part (`from`, `to`). `--apply` makes the project an upright video of that part (9:16 if it was 16:9). Fails when no line comes back. |
| `sections <project> [--length 30] [--apply N]` | Up to 8 loop sections a whole number of bars long, near the length, the strongest opening first. A section starts on the beat a line starts on (or the beat before it) and gets one bar more or less when that ends it just before the next line comes in. `--apply N` makes the project a looping upright video of section N (`loop=true`). Needs the `align` extra. |
| `align <project> [--from 1:35] [--to 2:42] [--stem <vocals>]` | When each letter of the lines starting in that stretch is sung, saved as the project's `letters` (used by `highlight=letter`). By default an upright project's part, else the whole song. The vocals are separated from the song (demucs) and each letter is placed as one syllable (torchaudio MMS_FA). `--stem` takes a vocal track of the song made before and skips the separation. A line whose first letter comes more than 0.6 s after the line starts, whose last letter reaches the next line, or whose letters are bunched into less than 0.05 s each is placed again: from the starts of the words heard in it when the `auto` extra is installed, else evenly. It says how many lines it placed again, and `project show` marks them. The first run downloads the models, about 1.2 GB, once. Needs the `align` extra. |
| `check <project> [--from 1:35] [--to 2:42] [--stem <vocals>] [--write]` | Checks the line starts against the singing, without trusting them: every letter of every line in that stretch goes to the aligner as one sequence over the vocals (whole song by default, else as for `align`), and the alignment alone decides where each line falls. Each line is listed with its start (its first letter's time when it has letter times), the aligned start, the difference and a score from 0 to 1 (the median of its letters'). A line more than 0.25 s off with a score above 0.6 is marked `OFF`, and then the command exits 4. A line without letter times is measured after taking off the song's usual lead of its line starts before the singing (the median over the sure lines). With `--from`/`--to`, the first and last line of the stretch hear their neighbours' singing and are listed as `edge`, never marked. Held vowels and screams align with a low score and are listed, not marked. A line whose letters `align` could not hear and spread itself (`repaired` in the project) is also held against the stem's loudness, whatever its score: it is marked `OFF` with why when the voice is silent at its start (`silent`) or comes out of a pause where the aligner puts it and not at its start (`onset 77.16`), and `LOOK` when the two starts differ and the stem cannot tell; the `LOOK` lines are in `unsure` with `--json` and do not change the exit code. The share of sure lines is shown; under half, the rest should be checked by ear. The aligner hears the voice in 30 s windows that overlap by half and sit on the song's clock, each moment taken from the window it is nearest the middle of, so a line scores the same whichever stretch it is checked in. `--write` moves the lines there and saves: a sure line to its aligned first letter (keeping the lead the song had before its first letters, 0 to 0.5 s), an unsure one is left in place and noted `unsure`, with the time the voice comes back after a pause near there when it does (`onset 67.69`, else `no onset`). A move past the line before or after is not made and is noted `unsure` (order). Letter times are written too; letters that hold the vowel before them (`아아아`, `까아`) are spread over the hold. Noted lines show in `project show`. Before saving it keeps the project file as it was beside it, as `project.before-check-<date-time>.json`, and prints that path, so timing set by hand survives a wrong run. `--stem` takes a vocal track of the song made before; without it the vocals are separated first (demucs). Without `--write` it changes nothing in the project. Needs the `align` extra. |
| `retake <project> <song> [--stem <vocals>] [--old-stem <vocals>] [--write]` | Carries the line and letter times onto another recording of the song: a new take, or the same one cut or cleaned. For each line the loudness of the singing around it is looked for in the new recording, and one path of shifts is chosen through all lines, so a drift or a bar put in is followed while a chorus that comes back does not pull its line away. Then all lines are aligned at once on the new singing, as for `check`. A line whose two times are within 0.25 s is settled, on the aligned time when the model is sure of it, else on the shifted one if the singing there is like the old recording's (0.7 or more). Any other keeps the shifted time and is marked `UNSURE` with why: `aligned +1.50 s away` (with `not heard clearly` when the model is not sure either), `sung differently, not heard clearly`, `letters bunched`, `order`, `past the end`. Each line is listed with its old and new start, its shift and how alike the singing is there (-1 to 1). The last line names the `UNSURE` ones worst first: the two times furthest apart, then the singing least alike. An empty line moves with the line before it. What the videos set in seconds of the song (`clip_from`, `clip_to`, `outro_title`, kept parts, a video over the song) is not moved but listed, with where it falls now. `--write` copies the recording into the project folder (`song-2.flac` when `song.flac` is taken; the old song stays), makes it the project's song and moves the lines; the unsure ones are noted for a look and show in `project show`. The project file from before is kept as `project.before-retake-<date-time>.json`. Without `--write` it changes nothing. The vocals of both recordings are separated first (demucs), or given with `--stem` (the new one's) and `--old-stem`. Needs the `align` extra. |
| `project lines <project> --shift -0.3` | Moves every timed line; `--range 5` or `--range 5-9` moves only those lines. |
| `project lines <project> --set 5=1:12.4 --text 5="new words"` | Changes one line's time or text. Times take `72.4` or `1:12.4`. |
| `project lines <project> --import <subtitles>` / `--from-lyrics <file>` | Lines and times again from a subtitle file, or lines without times from a lyrics file. Letter times (`letters`) of lines whose number or text no longer match are dropped. |
| `project lines <project> --letters 5=72.4,72.7,73.1` | Sets when each letter of line 5 is sung, saved in `letters` (used by `highlight=letter`). One time per letter or mark but spaces, or one per letter and digit (a mark takes the time of the letter before it). Once the line's text changes, the times are no longer used. |
| `srt <project> [--out <folder>]` | Saves the whole song's `<title>.srt` on the 16:9 video's clock and, for an upright project, that video's `<title>_shorts.srt`. The upright video's times count from the start of its part; with a lead-in at the end (`loop_lead`) its line comes last. The default folder is the project folder. |
| `auto <project> [--model ..] [--apply] [--strict]` | Listens to the song and times each line. Shows the result and the lines to check; `--apply` saves it into the project. |
| `words <song or project> --from 1:10 --to 1:20 [--model ..]` | The words heard in that stretch with their start and end times, for timing a line that was not found. |
| `render <project> [--out <mp4>] [--clip 1:00,1:10] [--quick]` | Makes the video. A whole video also gets `.srt`, `.lrc` and `.png` beside it. The default name is `<title>.mp4` in the project folder. Before it starts it lists the lines of the video that would show wrong, each with why: a line automatic timing did not find, two lines with one start, and with `highlight=letter` letter times that are missing, for other text, or wrong (late, past the next line, bunched, early). The page writes them to its log. |
| `still <project> [--at 1:05] [--out <png>]` | Saves one frame as an image. |
| `output list <project>` | The videos made from the song (outputs): id, shape, part, file name, and which one is current. |
| `output show <project> [ID]` | One output's look settings and the lines, like `project show`. |
| `output add <project> ID [--from ID] [--shape tall]` | A new output copied from another one (default: the current one), its shape changed (`wide`, `tall`, `square`, `portrait`). It becomes the current one. An id is lowercase letters, digits and `-`. A second output of one shape gets `-2` in its file name (`<title>_shorts-2.mp4`). |
| `output import <project> <other project>` | Adds the current output of another project of the same song (a Short made as a copy of the folder, say) and makes it the current one. The lines and letter times must be the same; otherwise it lists the lines that differ and changes nothing (exit 2). The moving picture, the video and a font kept in that folder are copied in, and no file here is replaced. Title, artist, album, date, song, cover and title picture stay this project's; `not_imported` names the ones that differ. The other project is left as it is. |
| `output use <project> ID` / `output remove <project> ID` | Makes an output the current one, or removes it (not the last one). Its files stay. |

Lines and letter times belong to the song and every output uses them; the look settings, the
moving picture and `video=` belong to one output. Commands work on the current output.
`render`, `still`, `srt`, `chorus`, `sections`, `align`, `check`, `project show` and `project set` take
`--output ID` to work on another one without changing which one is current.

`video=` and `title_image=` of `project set` replace or delete only the file the project listed, and
only when no other output uses it. Other files in the folder stay, whatever their names; a copy whose
name is taken gets a number (`video-2.mp4`).

Every command takes `--json` and then prints one JSON object. Progress goes to standard error.
Output is UTF-8 whatever the console is set to.

| Exit code | Meaning |
|---|---|
| 0 | done |
| 1 | failed (the reason on standard error, and as `error` with `--json`) |
| 2 | the command was given wrong (unknown key, a value that is not a time, no such line) |
| 3 | not enough memory |
| 4 | made, but some lines need a check (only with `--strict`); for `check`, a line is off (not with `--write`) |

Trying it on the demo song (`timing.srt` is your own subtitle file):

```sh
uv run coverlyric project new demo-song --audio src/coverlyric/demo/tone.wav --cover src/coverlyric/demo/cover.png --title "Demo song"
uv run coverlyric project lines demo-song --import timing.srt
uv run coverlyric project set demo-song lead=1 height=720
uv run coverlyric render demo-song
```

## From an AI client (MCP)

`coverlyric mcp` offers the commands above as tools an AI client can call. It
talks over stdio on this computer only, and needs the `mcp` extra.

```sh
uv sync --extra mcp
uv run coverlyric mcp
```

| Tool | What it does |
|---|---|
| `project_show`, `project_set` | `project show`, `project set` (`output` picks the video) |
| `lines_get`, `lines_set_text`, `lines_set_time`, `lines_shift` | read lines; set a line's text or start; move one line or a range |
| `output_list`, `output_add`, `output_use` | `output list`, `add`, `use` |
| `still` | one frame at a time, as a PNG image |
| `clip_render` | a small preview video of a stretch; answers its path |
| `render` | the whole video with its thumbnail, SRT and LRC; reports progress |
| `open_page` | only when the user asks: the page on that project, the open one if there is one |

A project is given by its folder, and `project.json` is its only state: nothing is kept between
calls, and a change is saved at once. Files made by `still` and `clip_render` are in `.cache/mcp/`
and can be deleted.

### Connect a client

`coverlyric mcp --config` prints the setting that starts this coverlyric's server, with this
computer's absolute paths: `uv run` in this folder (the installed program's own uv when run from
it), or the `coverlyric` program on PATH. Run it in the copy the client should use.

```sh
uv run coverlyric mcp --config
```

The Claude app takes the printed `mcpServers` entry in its settings file (Settings, Developer, Edit
Config), added next to any servers already there; restart the app after saving. Claude Code takes
the inner `coverlyric` object: `claude mcp add-json coverlyric '<that object>'`.

The server tells the client how to use the tools: times are seconds or m:ss on the song's clock (also
for a Short), lines count from 1, and a change is checked with `still` and `clip_render` before a
full `render`.

## The installed program

The Start menu shortcut runs `가사영상 만들기.bat`, which runs `tools/start.ps1`. It runs
`uv run --frozen --no-dev coverlyric` with the `uv\uv.exe` the installer ships. The data folder is
`COVERLYRIC_HOME`, else the first line of `%LOCALAPPDATA%\coverlyric\data-folder.txt` (written by the
installer), else `Documents\coverlyric`.

`align`, `check`, `retake` and `sections` need the `align` extra. torch 2.7 runs on Python 3.12 and 3.13 only, so they run in an environment of their own:

```powershell
uv run --isolated --python 3.13 --extra align coverlyric align <project>
```

Without it they print this command and exit 1.

## Project file

The page saves the work in `작업 중/project.json`: the song and cover paths, each line's start time
and text, the look (`style`) and the lines automatic timing asked to check (`notes`). Videos go to
the save folder (`만든 영상/` at first). The command-line commands work on that folder too.

The videos made from the song are listed in `outputs`, each with its `id`, look (`style`), moving
picture (`anim`) and video (`video`); `current` is the one being worked on. Lines and letter times
belong to the song, once, and every output uses them. An older file without `outputs` opens as one
output.

`letters` holds when each letter of a line is sung, for `highlight=letter`. An entry is
`{"n": 3, "text": "아리랑 아리랑", "times": [12.0, 12.3, ...]}`: the line number from 1, the line's
text when it was timed, and seconds, one per letter but spaces or one per letter and digit. In the
second case a punctuation mark takes the time of the letter before it. An entry whose line text has
changed since, or whose line has no time, is not used.

## Environment variables

| Variable | Meaning |
|---|---|
| `COVERLYRIC_HOME` | folder for work and videos (same as `--home`) |
| `COVERLYRIC_NO_BROWSER` | any value: do not open the browser |
| `COVERLYRIC_ENCODER` | H.264 encoder (`libx264`, `h264_nvenc`, `h264_qsv`, `h264_amf`); default: the first that works on this PC |

## Fonts

The bundled fonts are under the SIL Open Font License 1.1; each licence file is next to its font in
`src/coverlyric/fonts/`: Noto Sans KR, NanumGothic Bold, Do Hyeon, Black Han Sans, Nanum Brush Script,
East Sea Dokdo.
