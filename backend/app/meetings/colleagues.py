"""Whether two accounts are colleagues: the same verified work email domain (ADR 0002).

Knowing a call's link is no proof of being on the Owner's team, as the client has it too. Clerk
verifies every email, so an address at the Owner's own domain is.
"""

from app.accounts import normalize_email

_PROVIDERS = frozenset(
    {
        "gmail", "googlemail", "yahoo", "ymail", "rocketmail", "hotmail", "outlook", "live",
        "msn", "icloud", "aol", "gmx", "yandex", "protonmail", "proton", "tutanota", "tuta",
        "fastmail", "hey", "zohomail", "rediffmail", "rediff", "sify", "indiatimes", "mail",
        "inbox", "bk", "list", "email", "qq", "163", "126", "yeah", "sina", "foxmail", "naver",
        "daum", "hanmail", "web", "t-online", "freenet", "orange", "wanadoo", "free", "laposte",
        "sfr", "libero", "virgilio", "tiscali", "seznam", "wp", "o2", "onet", "interia",
        "rambler", "ukr", "bol", "uol", "terra", "comcast", "verizon", "att", "sbcglobal",
        "bellsouth", "cox", "charter", "btinternet", "btopenworld", "virginmedia", "sky",
        "talktalk", "ntlworld", "bigpond", "optusnet", "shaw", "rogers", "sympatico",
        "hushmail", "duck", "mailinator", "guerrillamail", "yopmail", "10minutemail",
        "temp-mail",
    }
)  # fmt: skip
"""Names of providers anyone can get an address from, under whatever ending ("yahoo.co.in")."""
_PROVIDER_DOMAINS = frozenset({"me.com", "mac.com", "pm.me", "ya.ru", "passport.com"})
"""Those whose name alone would also match companies' domains."""


def are_colleagues(email: str, other: str) -> bool:
    """Never for addresses at a public provider: strangers share those domains."""
    domain = _domain(email)
    return bool(domain) and domain == _domain(other) and not _is_public(domain)


def _domain(email: str) -> str:
    return normalize_email(email).rpartition("@")[2]


def _is_public(domain: str) -> bool:
    return domain in _PROVIDER_DOMAINS or domain.partition(".")[0] in _PROVIDERS
