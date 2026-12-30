import pytest

from app.transcript.agent_name import without_phantom_name


@pytest.mark.parametrize(
    ("heard", "kept"),
    [
        ("अगर मामला पेचीदा हो जाए तो? को कॉल।", "अगर मामला पेचीदा हो जाए तो?"),
        ("Kya tum Hindi mein baat kar sakte ho? CoCall.", "Kya tum Hindi mein baat kar sakte ho?"),
        ("The plan is set. CoCall. Co call.", "The plan is set."),
        ("Ready? cocal", "Ready?"),
        # Said, not added: the name inside a sentence, or the name alone (a Wake Phrase).
        ("Thanks, CoCall.", "Thanks, CoCall."),
        ("CoCall.", "CoCall."),
        (
            "The plan is set. CoCall, what do you think?",
            "The plan is set. CoCall, what do you think?",
        ),
        ("Hello. Call me.", "Hello. Call me."),
        ("We spoke. Local.", "We spoke. Local."),
    ],
)
def test_only_a_closing_bare_name_after_other_sentences_is_dropped(heard: str, kept: str) -> None:
    assert without_phantom_name(heard) == kept
