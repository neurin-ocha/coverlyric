"""The developer tools in tools/ still run against the package as it is."""

import json
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def test_frames_draws_each_case_it_is_asked_for(tmp_path):
    out = tmp_path / "frames.json"
    shots = tmp_path / "png"
    shots.mkdir()
    subprocess.run(
        [
            sys.executable,
            TOOLS / "frames.py",
            "dump",
            out,
            "--only",
            "case,tall-disc@draft",
            "--png",
            shots,
        ],
        check=True,
    )
    found = json.loads(out.read_text(encoding="utf-8"))
    assert set(found) == {"case", "tall-disc@draft", "_from"}
    assert all(len(sha) == 64 for key in ("case", "tall-disc@draft") for sha in found[key].values())
    assert len(list(shots.glob("*.png"))) == len(found["case"]) + len(found["tall-disc@draft"])


def test_bench_times_the_demo():
    run = subprocess.run(
        [sys.executable, TOOLS / "bench.py", "--frames", "2"],
        capture_output=True,
        check=True,
        text=True,
    )
    assert json.loads(run.stdout)["ms_per_frame"] > 0
