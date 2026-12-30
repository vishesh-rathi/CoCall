"""The voice page's player (its AudioWorklet), run under Node: what it plays and reports as the
backend pauses, resumes and stops it (tickets 31, 35)."""

import json
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

NODE = shutil.which("node")
HARNESS = Path(__file__).with_name("worklet_harness.mjs")
PAGE = str(files("app.voice").joinpath("assets/page.html"))
JITTER = 1920
"""120 ms at 16 kHz: with less than this buffered, playing waits."""
FADE_MAX = 800
"""Samples to fade to silence: about 30 ms, with room."""

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node to run the page's worklet")


def run(*steps: dict[str, Any]) -> tuple[list[dict[str, Any]], list[float]]:
    assert NODE is not None
    done = subprocess.run(
        [NODE, str(HARNESS), PAGE],
        input=json.dumps(steps),
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    result = json.loads(done.stdout)
    return result["reports"], result["out"]


def pcm(segment: int, length: int, value: float) -> dict[str, Any]:
    return {"send": {"type": "pcm", "segment": segment, "length": length, "value": value}}


def control(kind: str) -> dict[str, Any]:
    return {"send": {"type": kind}}


def play(samples: int) -> dict[str, Any]:
    return {"run": samples}


def test_it_plays_each_segment_and_reports_it_drained() -> None:
    reports, out = run(pcm(1, 4000, 0.5), play(JITTER + 4000 + 256))

    assert reports == [
        {"type": "playing", "segment": 1},
        {"type": "drained", "segment": 1, "samples": 4000},
    ]
    assert max(out) == pytest.approx(0.5, abs=0.01)


def test_a_pause_fades_out_reports_how_far_it_got_and_keeps_the_rest() -> None:
    reports, out = run(pcm(1, 8000, 0.5), play(JITTER + 3000), control("pause"), play(2000))

    paused = [r for r in reports if r["type"] == "paused"]
    assert len(paused) == 1 and paused[0]["segment"] == 1
    # It started at once (more than the jitter buffer was there), and is silent in ~30 ms.
    assert JITTER + 3000 < paused[0]["samples"] < JITTER + 3000 + FADE_MAX
    assert out[-1000:] == [0.0] * 1000
    assert not any(r["type"] in ("drained", "stopped") for r in reports)


def test_a_resume_goes_on_from_the_start_of_the_sentence() -> None:
    reports, _ = run(
        pcm(1, 8000, 0.5),
        play(JITTER + 3000),
        control("pause"),
        play(2000),
        control("resume"),
        play(JITTER + 8000 + 512),
    )

    drained = [r for r in reports if r["type"] == "drained"]
    assert drained == [{"type": "drained", "segment": 1, "samples": 8000}]


def test_a_resume_after_a_sentence_ended_goes_on_with_the_next_one() -> None:
    reports, _ = run(
        pcm(1, 2000, 0.5),
        pcm(2, 2000, 0.5),
        play(JITTER + 2000 + 300),
        control("pause"),
        play(1000),
        control("resume"),
        play(4000),
    )

    assert [r for r in reports if r["type"] == "drained"] == [
        {"type": "drained", "segment": 1, "samples": 2000},
        {"type": "drained", "segment": 2, "samples": 2000},
    ]


def test_a_duck_lowers_the_volume_and_an_unduck_lifts_it() -> None:
    _, out = run(
        pcm(1, 16000, 0.5), play(JITTER + 1000), control("duck"), play(2000), control("unduck"),
        play(2000),
    )  # fmt: skip

    ducked, lifted = out[JITTER + 2500], out[JITTER + 4900]
    assert ducked == pytest.approx(0.15, abs=0.01)
    assert lifted == pytest.approx(0.5, abs=0.01)


def test_a_stop_fades_out_drops_everything_and_reports_how_far_it_got() -> None:
    reports, out = run(pcm(1, 8000, 0.5), pcm(2, 8000, 0.5), play(JITTER + 3000),
                       control("stop"), play(4000))  # fmt: skip

    [stopped] = [r for r in reports if r["type"] == "stopped"]
    assert stopped["segment"] == 1
    assert JITTER + 3000 < stopped["samples"] < JITTER + 3000 + FADE_MAX
    assert out[-2000:] == [0.0] * 2000
    assert not any(r.get("segment") == 2 for r in reports)


def test_a_stop_while_paused_is_reported_at_once() -> None:
    reports, _ = run(pcm(1, 8000, 0.5), play(JITTER + 3000), control("pause"), play(1000),
                     control("stop"))  # fmt: skip

    assert reports[-1]["type"] == "stopped" and reports[-1]["segment"] == 1


def test_a_stop_with_nothing_playing_is_reported_too() -> None:
    reports, _ = run(control("stop"))

    assert reports == [{"type": "stopped", "segment": None, "samples": None}]
