"""What counts as a personal identifier or a credential (ADR 0017), and what never does."""

import bisect
import time
from statistics import median

import pytest

from app.privacy import Kind, detection, find
from tests.privacy.corpus import CORPUS

PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    "MIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo4lgOEePzNm0tRgeLezV6ffAt0gun\n"
    "-----END RSA PRIVATE KEY-----"
)
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"


def found(text: str) -> list[tuple[Kind, str]]:
    return [(f.kind, text[f.start : f.end]) for f in find(text)]


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("Call me on +91 98765 43210 tomorrow", Kind.PHONE, "+91 98765 43210"),
        ("my number is 9876543210", Kind.PHONE, "9876543210"),
        ("मेरा नंबर 98765 43210 है", Kind.PHONE, "98765 43210"),
        ("Klaus: call me on 030 901820 after lunch", Kind.PHONE, "030 901820"),
        ("பாஸ்வேர்ட் Tiger@2026 தான்", Kind.CREDENTIAL, "Tiger@2026"),
        ("try Summer#2026x on the staging box", Kind.CREDENTIAL, "Summer#2026x"),
        ("Mei: my WhatsApp is 9123 4567", Kind.PHONE, "9123 4567"),
        ("João: the phone is (11) 91234-5678", Kind.PHONE, "(11) 91234-5678"),
        ("Ahmed: फोन 0100 123 4567 पर करना", Kind.PHONE, "0100 123 4567"),
        ("Ingrid: ring me at 21 23 45 67", Kind.PHONE, "21 23 45 67"),
        ("write to rahul.sharma@acme.co.in", Kind.EMAIL, "rahul.sharma@acme.co.in"),
        ("card 4111 1111 1111 1111 exp 12/27", Kind.CARD, "4111 1111 1111 1111"),
        ("Aadhaar 2345 6789 0124", Kind.AADHAAR, "2345 6789 0124"),
        ("PAN is ABCPE1234F", Kind.PAN, "ABCPE1234F"),
        ("passport number J8369854", Kind.PASSPORT, "J8369854"),
        ("account number 50100123456780", Kind.BANK_ACCOUNT, "50100123456780"),
        ("a/c 50100123456789", Kind.BANK_ACCOUNT, "50100123456789"),
        ("pay rahul@okhdfcbank on UPI", Kind.UPI, "rahul@okhdfcbank"),
        ("IBAN GB82 WEST 1234 5698 7654 32", Kind.IBAN, "GB82 WEST 1234 5698 7654 32"),
        ("AWS key AKIAIOSFODNN7EXAMPLE", Kind.CREDENTIAL, "AKIAIOSFODNN7EXAMPLE"),
        ("ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789", Kind.CREDENTIAL, None),
        ("use sk-or-v1-abcdefghijklmnopqrstuvwxyz0123", Kind.CREDENTIAL, None),
        (f"token {JWT}", Kind.CREDENTIAL, JWT),
        (PEM, Kind.CREDENTIAL, PEM),
        ("password: Tr0ub4dor&3", Kind.CREDENTIAL, "Tr0ub4dor&3"),
        ("the OTP is 482913", Kind.CREDENTIAL, "482913"),
        ('api_key = "abcd1234efgh"', Kind.CREDENTIAL, "abcd1234efgh"),
        (
            "Authorization: Bearer abcdefghijklmnop1234567890",
            Kind.CREDENTIAL,
            "abcdefghijklmnop1234567890",
        ),
        ("rzp_live_ILgsfZCZoFIKMb", Kind.CREDENTIAL, None),
        ("hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ01234567", Kind.CREDENTIAL, None),
        ("secret wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", Kind.CREDENTIAL, None),
        (
            "use Xk9pQ2mZ7vR4tL8wN3bF6hJ1sD5gA0cE here",
            Kind.CREDENTIAL,
            "Xk9pQ2mZ7vR4tL8wN3bF6hJ1sD5gA0cE",
        ),
        (
            "https://bucket.s3.amazonaws.com/f.pdf?X-Amz-Signature=9f8e7d6c5b4a39281706f5e4d3c2b1a0",
            Kind.CREDENTIAL,
            "9f8e7d6c5b4a39281706f5e4d3c2b1a0",
        ),
        ("mera password abc@1234 hai", Kind.CREDENTIAL, "abc@1234"),
        ("password hai Tiger@2024", Kind.CREDENTIAL, "Tiger@2024"),
        ("OTP 482913 aaya", Kind.CREDENTIAL, "482913"),
        ("CVV: 123", Kind.CREDENTIAL, "123"),
        ("pay ravi@axisbank", Kind.UPI, "ravi@axisbank"),
        ("GSTIN 27ABCPE1234F1Z5", Kind.GSTIN, "27ABCPE1234F1Z5"),
        ("DL number MH12 20110012345", Kind.DRIVING_LICENCE, "MH12 20110012345"),
        ("DOB 12/04/1988", Kind.DATE_OF_BIRTH, "12/04/1988"),
        ("she was born on 12 April 1988", Kind.DATE_OF_BIRTH, "12 April 1988"),
        ("server 103.21.244.7", Kind.IP_ADDRESS, "103.21.244.7"),
        ("host 2001:db8:85a3::8a2e:370:7334", Kind.IP_ADDRESS, "2001:db8:85a3::8a2e:370:7334"),
        ("call 050 123 4567", Kind.PHONE, "050 123 4567"),
    ],
)
def test_identifiers_and_credentials_are_found(text: str, kind: Kind, value: str | None) -> None:
    [(found_kind, found_value)] = found(text)

    assert found_kind is kind
    assert found_value == (value if value is not None else text.split()[-1])


def test_credentials_in_a_connection_string_are_found() -> None:
    [(kind, value)] = found("DATABASE_URL=postgres://admin:s3cretPw@db.example.com/cocall")

    assert kind is Kind.CREDENTIAL
    assert "s3cretPw" in value


@pytest.mark.parametrize(
    "text",
    [
        "We can do ₹40 lakh for 200 seats, that's ₹1,00,000 per month.",
        "The meeting is at 3:30 PM on 05-Dec-2026; revenue grew 12% to 9,999 users.",
        "Our ARR is 12500000 and we have 1500 customers since 2019.",
        "हमने 40 लाख का डील किया, 15 प्रतिशत डिस्काउंट",
        "Rahul from Acme in Mumbai said the contract renews on 1 April.",
        "the password is changed every month, and the secret sauce is service",
        "GST number 27AAPFU0939F1ZV, pin code 400001",
        "see https://acme.com/pricing or acme.com",
        "Ticket 9876 and room 123456 are booked",
        "Our pin is in Mumbai; the account team will follow up",
        "50100123456780 units shipped",
        "the password is changed every month; password hai change karna",
        "We met him at acme.com and spoke to one or two people, do teen din mein",
        "Section 1.2.3.4 of v10.12.3.1 covers it; build 550e8400-e29b-41d4-a716-446655440000",
        "commit 9fceb02d0ae598e95dc970b74767f19372d61af8 in /Users/priya/projects/cocall/backend",
        "getUserAccountDetailsFromDatabase and calculateMonthlyRecurringRevenue",
        "The pilot runs 12/04/2026 to 31-05-2026 and the renewal is 1 April 2027",
        "Acme's GSTIN is 27AABCA1234F1Z5, on every invoice",
        "ping @priya and @rahul on Slack; the token bucket refills every second",
        "room 4, 5, 6 and 7 at 10:30; ratio 3:2:1; 4 to 5 weeks",
        "Let's have a call on 31-05-2026 at 10:30, after the 2025-2026 review",
        "The phone budget is 4 500 000 euros and mobile sales hit 12500000",
        "Order number 45678912 shipped; call me if it slips",
        "ping @priya2026, tag #launch2026; C#10 and count+=1 in v2.1",
    ],
)
def test_ordinary_meeting_talk_has_nothing_to_find(text: str) -> None:
    """Names, places, amounts and dates are what answers and Claims are about."""
    assert found(text) == []


def test_a_long_number_is_an_account_only_next_to_a_word_like_account() -> None:
    """ "a/c 50100123456789" above passes the card checksum too, and is still an account."""
    assert found("50100123456780 units shipped") == []
    assert found("account number 50100123456780") == [(Kind.BANK_ACCOUNT, "50100123456780")]


@pytest.mark.parametrize(
    "text",
    ["Klaus: it is 030 901820 now", "Mei: the order is 9123 4567", "Ingrid: total 21 23 45 67"],
)
def test_a_local_number_from_further_away_needs_a_word_for_a_phone_before_it(text: str) -> None:
    """Most order and invoice numbers are some country's local phone number."""
    assert found(text) == []


def test_where_matches_overlap_the_longer_one_wins() -> None:
    """The key inside a PEM block, the digits inside a JWT: one credential, found once."""
    text = f"{PEM}\nand then {JWT}"

    assert found(text) == [(Kind.CREDENTIAL, PEM), (Kind.CREDENTIAL, JWT)]


def test_every_occurrence_is_found_in_order() -> None:
    text = "AKIAIOSFODNN7EXAMPLE, then 9876543210, then AKIAIOSFODNN7EXAMPLE again"

    assert [kind for kind, _ in found(text)] == [Kind.CREDENTIAL, Kind.PHONE, Kind.CREDENTIAL]


def test_a_long_transcript_takes_well_under_a_second() -> None:
    """A whole Transcript goes into one answer; detection must not stall it."""
    line = "Rahul: For 200 seats, ₹40 lakh a year, onboarding 3 weeks from 05-Dec-2026, right?\n"
    transcript = line * 2_400  # about 200k characters
    find(transcript)  # warm

    started = time.perf_counter()
    assert find(transcript) == []
    assert time.perf_counter() - started < 1.5


def test_a_sheet_of_long_numbers_stays_linear() -> None:
    """Thousands of weak candidates (12-digit ids, each checked for an Aadhaar) once made
    Presidio's context search quadratic."""
    sheet = "\n".join(f"order {100000000000 + n * 7919}" for n in range(8_000))

    started = time.perf_counter()
    find(sheet)
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("my number is nine eight seven six five four three two one zero", Kind.PHONE, None),
        ("number double nine eight seven six five four three two one", Kind.PHONE, None),
        ("मेरा नंबर ९८७६५४३२१० है", Kind.PHONE, "९८७६५४३२१०"),
        (
            "number \uff19\uff18\uff17\uff16\uff15\uff14\uff13\uff12\uff11\uff10",
            Kind.PHONE,
            "\uff19\uff18\uff17\uff16\uff15\uff14\uff13\uff12\uff11\uff10",
        ),
        ("number 98765\u200b43210", Kind.PHONE, "98765\u200b43210"),
        ("number 9876\u202e543210", Kind.PHONE, "9876\u202e543210"),
        ("mail john dot doe at gmail dot com", Kind.EMAIL, "john dot doe at gmail dot com"),
        ("write to john [at] acme [dot] in", Kind.EMAIL, "john [at] acme [dot] in"),
        ("john @ acme.com", Kind.EMAIL, "john @ acme.com"),
        ("card four one one one one one one one one one one one one one one one", Kind.CARD, None),
    ],
)
def test_identifiers_hidden_or_garbled_are_found_where_they_stand(
    text: str, kind: Kind, value: str | None
) -> None:
    """Said as words, written in another script, split by invisible characters or spelt out:
    found, and replaced as written."""
    [(found_kind, found_value)] = found(text)

    assert found_kind is kind
    if value is None:
        assert found_value.split()[-1] == text.split()[-1]
        assert found_value.split()[0] in {"nine", "double", "four"}
    else:
        assert found_value == value


def test_a_credential_wins_over_a_number_found_inside_it() -> None:
    """The digits at the end of a token read as a phone number; the whole token must go."""
    text = "Authorization: Bearer abcdefghijklmnop1234567890"

    assert found(text) == [(Kind.CREDENTIAL, "abcdefghijklmnop1234567890")]


def test_a_document_link_is_not_a_credential() -> None:
    """A link's path carries ids, not keys; only a signing parameter does."""
    text = "see https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789aBcD/edit"

    assert found(text) == []


def test_the_same_transcript_one_line_longer_is_not_read_again() -> None:
    """Every question sends the Transcript again; only its new line is read (ADR 0017)."""
    lines = [f"{text} ({n})" for n, (text, _) in enumerate(CORPUS * 40)]
    transcript = "\n".join(lines)[:200_000]
    started = time.perf_counter()
    previous = find(transcript)
    whole = time.perf_counter() - started

    # Measure several distinct cache misses so one scheduling pause doesn't decide the test.
    timings: list[float] = []
    for n in range(5):
        extended = f"{transcript}\nRavi: one more thing, call me on +91 91234 5678{n}"
        started = time.perf_counter()
        found_again = find(extended)
        timings.append(time.perf_counter() - started)
        assert found_again[:-1] == previous
        assert found_again[-1].kind is Kind.PHONE
        assert extended[found_again[-1].start : found_again[-1].end].endswith(f"5678{n}")
    assert median(timings) < whole / 10


def test_the_corpus_read_as_one_text_finds_what_each_line_alone_does() -> None:
    """Lines are read and remembered one by one, each with the words before it for context:
    nothing a line holds is lost, nor anything found that the line alone doesn't hold."""
    texts = [text for text, _ in CORPUS]
    joined = "\n".join(texts)
    starts = [0]
    for text in texts:
        starts.append(starts[-1] + len(text) + 1)

    by_line: list[set[tuple[Kind, str]]] = [set() for _ in texts]
    for each in find(joined):
        n = bisect.bisect_right(starts, each.start) - 1
        by_line[n].add((each.kind, joined[each.start : each.end]))

    for text, got in zip(texts, by_line, strict=True):
        assert got == set(found(text)), text


def test_what_detection_remembers_is_keyed_by_hashes_never_the_text() -> None:
    key = "AKIAIOSFODNN7EXAMPLE"
    find(f"Ravi: the AWS key is {key}")

    remembered = detection._SEEN.keys()  # pyright: ignore[reportPrivateUsage]

    assert remembered
    assert all(len(k) == 16 and key.encode() not in k for k in remembered)
