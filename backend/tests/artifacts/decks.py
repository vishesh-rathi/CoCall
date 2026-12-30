"""Reading a rendered Deck back in tests: python-pptx leaves shapes, charts and their XML untyped,
so they are reached through `untyped` here and nowhere else."""

from collections.abc import Iterator
from typing import Any

from pptx.slide import Slide


def untyped(owner: object) -> Any:
    return owner


def texts(slide: Slide) -> list[str]:
    """The text of every shape on the slide that holds text."""
    return [untyped(shape).text_frame.text for shape in slide.shapes if shape.has_text_frame]


def runs(slide: Slide) -> Iterator[Any]:
    for shape in slide.shapes:
        if shape.has_text_frame:
            for paragraph in untyped(shape).text_frame.paragraphs:
                yield from paragraph.runs


def chart_plot(slide: Slide) -> Any:
    """The first plot of the slide's one chart."""
    [graphic] = [shape for shape in slide.shapes if shape.has_chart]
    return untyped(graphic).chart.plots[0]
