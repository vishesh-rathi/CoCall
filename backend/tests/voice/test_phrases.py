import struct

import anyio
import pytest

from app.voice.phrases import WORDINGS, Phrases, phrase_language, shaped
from tests.fakes.synthesis import FakeBulbul, clip_for
from tests.waiting import until


@pytest.mark.parametrize(
    ("language", "code"),
    [("hi-IN", "hi-IN"), ("hi", "hi-IN"), ("or-IN", "od-IN"), ("fr-FR", "en-IN"), (None, "en-IN")],
)
def test_a_language_picks_its_wording_or_english(language: str | None, code: str) -> None:
    assert phrase_language(language) == code


def test_every_bulbul_language_has_every_phrase() -> None:
    assert len(WORDINGS) == 11
    assert all(w.apology and w.searching and w.disclaimer for w in WORDINGS.values())


def test_no_phrase_trails_off_in_an_ellipsis_which_bulbul_makes_sound_choppy() -> None:
    texts = [t for w in WORDINGS.values() for t in (w.apology, w.searching, w.disclaimer)]
    assert not [t for t in texts if "…" in t or "..." in t]


def pcm(*samples: int) -> bytes:
    return struct.pack(f"<{len(samples)}h", *samples)


def samples_of(data: bytes) -> list[int]:
    return list(struct.unpack(f"<{len(data) // 2}h", data))


def test_a_clip_loses_the_silence_around_it_but_keeps_a_margin() -> None:
    loud = [10_000] * 2_000
    clip = samples_of(shaped(pcm(*[0] * 1_000, *loud, *[3] * 1_000)))
    # 20 ms (320 samples) of the quiet edges are kept on each side.
    assert len(clip) == 320 + 2_000 + 320


def test_a_clip_fades_in_and_out_so_it_never_clicks() -> None:
    clip = samples_of(shaped(pcm(*[10_000] * 4_000)))
    assert clip[0] == 0
    assert clip[-1] == 0
    assert clip[64] == 5_000  # halfway through the 8 ms fade-in
    assert clip[2_000] == 10_000
    assert max(abs(s) for s in clip[-640:]) < 10_000


def test_silence_or_nothing_shapes_to_nothing() -> None:
    assert shaped(b"") == b""
    assert shaped(pcm(0, 0, 0)) == b""
    assert len(shaped(b"\x01\x00\x02")) == 2  # a stray odd byte is dropped


async def test_phrases_are_synthesised_once_per_language_and_kept() -> None:
    bulbul = FakeBulbul()
    async with anyio.create_task_group() as background:
        phrases = Phrases(bulbul.synthesize, background)
        phrases.prepare("ta-IN")
        phrases.prepare("ta")
        await until(lambda: phrases.disclaimer("ta-IN") is not None)
        phrases.prepare("ta-IN")

        assert bulbul.synthesized == [
            ("ta-IN", WORDINGS["ta-IN"].apology),
            ("ta-IN", WORDINGS["ta-IN"].searching),
            ("ta-IN", WORDINGS["ta-IN"].disclaimer),
        ]
        assert phrases.apology("ta-IN") == shaped(clip_for(WORDINGS["ta-IN"].apology))
        assert phrases.searching("ta-IN") == shaped(clip_for(WORDINGS["ta-IN"].searching))
        assert phrases.disclaimer("ta-IN") == shaped(clip_for(WORDINGS["ta-IN"].disclaimer))


async def test_an_unprepared_language_has_no_phrases_but_apologises_in_english() -> None:
    async with anyio.create_task_group() as background:
        phrases = Phrases(FakeBulbul().synthesize, background)
        phrases.prepare("en-IN")
        await until(lambda: phrases.searching("en-IN") is not None)

        assert phrases.searching("bn-IN") is None
        assert phrases.apology("bn-IN") == shaped(clip_for(WORDINGS["en-IN"].apology))


async def test_failing_synthesis_leaves_no_phrases_and_can_be_tried_again() -> None:
    bulbul = FakeBulbul(synthesis_fails=True)
    async with anyio.create_task_group() as background:
        phrases = Phrases(bulbul.synthesize, background)
        phrases.prepare("hi-IN")
        await until(lambda: bulbul.synthesized)
        assert phrases.searching("hi-IN") is None

        bulbul.synthesis_fails = False
        phrases.prepare("hi-IN")
        await until(lambda: phrases.searching("hi-IN") is not None)
