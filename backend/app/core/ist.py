"""Every time a person reads, in India Standard Time and one format, wherever they are.

Times are stored and sent over the API as timezone-aware UTC; only what is shown is in IST.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
IST_FORMAT = "%d-%b-%Y %I:%M:%S %p"
"""25-Nov-2026 03:04:05 PM."""


def format_ist(at: datetime) -> str:
    """`at` as IST_FORMAT in IST. A naive time has no known zone, so it is refused."""
    if at.tzinfo is None:
        raise ValueError(f"{at!r} has no time zone, so its IST time is unknown")
    return at.astimezone(IST).strftime(IST_FORMAT)
