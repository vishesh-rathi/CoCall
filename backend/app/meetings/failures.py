"""Why the Agent never got into a call, or dropped out of it, in one plain sentence for the
Owner and Delegates."""

from app.bridge import BotTrouble

COULDNT_SEND = "CoCall couldn't be sent to the meeting."
LINK_NOT_USABLE = "CoCall couldn't use the meeting link."
NEVER_GOT_IN = "CoCall couldn't get into the call."
DROPPED_OUT = "CoCall dropped out of the call because of a technical problem."

_REASONS = {
    BotTrouble.REFUSED: "Someone in the call didn't let CoCall in, or removed it.",
    BotTrouble.NOT_ADMITTED: "Nobody let CoCall in from the waiting room in time.",
    BotTrouble.NOT_STARTED: "The meeting hadn't started.",
    BotTrouble.ALREADY_OVER: "The meeting had already ended.",
    BotTrouble.BAD_LINK: "The meeting link didn't lead to a call, or has expired.",
    BotTrouble.WRONG_PASSCODE: "The meeting link didn't have the right passcode.",
    BotTrouble.SIGN_IN_NEEDED: "The meeting only lets in people who are signed in or invited.",
    BotTrouble.LOCKED_OR_FULL: "The meeting was locked or full.",
    BotTrouble.BLOCKED: "The meeting's settings don't let assistants like CoCall in.",
}


def failure_reason(trouble: BotTrouble | None, *, was_in_call: bool) -> str:
    if was_in_call:
        return DROPPED_OUT
    return NEVER_GOT_IN if trouble is None else _REASONS[trouble]
