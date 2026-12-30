import pytest

from app.transcript.model import language_tag


@pytest.mark.parametrize("tag", ["hi-IN", "en", "en-US", "kok-IN"])
def test_a_language_tag_is_kept(tag: str) -> None:
    assert language_tag(tag) == tag


@pytest.mark.parametrize("value", [None, "", "Hindi and English", "x" * 40, "hi_IN; drop table"])
def test_anything_else_is_an_unknown_language(value: str | None) -> None:
    assert language_tag(value) is None
