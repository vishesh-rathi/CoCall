# Identifiers and credentials never reach a model provider

Personal identifiers and credentials are replaced by placeholders before any model request leaves the process, and put back in what the model writes. They are found with Microsoft Presidio and detect-secrets. Names, companies, places, amounts and dates are never redacted.

- **What is found** (`app.privacy.detection`):
  - **Read as a person or a transcriber writes it** (`app.privacy.normalising`). Detectors read a cleaned copy, and each match is traced back to where it stands in the original, so the original span is what gets replaced:
    - compatibility forms folded (fullwidth digits, ligatures);
    - invisible characters dropped (zero-width spaces and joiners, direction overrides, soft hyphens);
    - any script's digits read as 0-9 (Devanagari, Bengali and the rest);
    - digits said as words, in English, Hindi and Hinglish ("nine eight seven…", "double nine", "नौ आठ…"), once a run comes to 6 digits or more, and, in English, in pairs ("ninety eight seven sixty five…") once a run comes to 10;
    - email addresses spelt out ("ravi dot kumar at gmail dot com", "sales [at] acme [dot] io", "anita @ globex.com"). A plain "at" counts only before a mail provider or a spoken "dot", so "we met at acme.com" stays prose.
  - **Presidio's own recognizers:** phone numbers (python-phonenumbers: any country with a country code; without one, India, the US, the UK, the UAE, Australia and Canada wherever they stand, and about 95 other countries only just after a word for a phone such as "call", "WhatsApp" or "फोन", since together their local formats take seven in ten order and invoice numbers; dates, spans of years, ranges and round amounts a local format accepts are never phone numbers); emails; card numbers (Luhn, in groups split by spaces, hyphens or dots); IBANs; crypto wallets; US SSNs; Aadhaar (Verhoeff); PAN; Indian passport and voter ids. Two five-digit numbers or three four-digit ones straight after a price or plan word are prices; "98765, 43210" is a phone number only after a word for one; a PAN may be spelt out after "PAN".
  - **CoCall's Presidio recognizers:**
    - Indian bank account numbers, found only next to "account", "a/c" or "khata", in groups too after "account number"; a round or currency amount there isn't one unless called a number;
    - UPI ids, on known handles and on any `name@bank` with no domain after it;
    - a sole proprietor's GSTIN, which carries the person's PAN (a company's is on its invoices, so it stays);
    - Indian driving licences;
    - dates of birth, only next to "DOB", "birth", "born" or "जन्म" (other dates are what meetings are about);
    - IPv4 and IPv6 addresses that parse as one, but not section numbers like "1.2.3.4".
  - **Credentials:**
    - detect-secrets' vendor patterns (AWS, GitHub, GitLab, Slack, Stripe, OpenAI, Twilio, SendGrid and the rest; not its entropy detectors, which flag ordinary words);
    - whole JWTs, PEM private-key blocks, and `sk-…` and `AIza…` keys;
    - Razorpay, Hugging Face, Google OAuth, Shopify, Notion, Postman and Doppler tokens, and Slack webhooks;
    - credentials in URLs, and a link's signing or key parameter (`X-Amz-Signature=…`, `token=…`);
    - `Authorization: Bearer/Basic …` values;
    - an AWS secret key next to "aws" or "secret";
    - the value after "password:", "OTP is", "api_key=", "password hai" and the like, the value before a Hinglish verb ("mera password Tiger@2024 hai", "OTP 482913 aaya"), and the digits after "OTP", "CVV" or "MPIN", said digit by digit too. A description ("OTP is 6-digit", "API key: required") isn't a value, nor is a six-digit postcode after "PIN" where a place or delivery is named;
    - any other long token that looks random: mixed case with digits or symbols, at least 32 characters and 4.2 bits a character, and not in a link's path. A UUID, a commit hash or a camelCase name doesn't qualify.
    - a password-shaped word in any language, with or without a word for a password before it: 8 to 64 letters and digits with one of `@#$%&!*^~` inside ("Tiger@2026"). An email, a UPI id, a link, a handle, a hashtag or code ("+", "=" and "_" don't count) doesn't qualify. Nor do "US$50000", "50%discount" or "AT&T2026". This is how a password said in Tamil, Bengali or Urdu is caught: no list of words for "password" in each language.
  - Matches scoring below 0.4 are ignored. Checksummed and vendor-specific matches score far above that. Weak patterns (a passport-like code, a long number, a date) reach it only with a context word.
  - Where matches overlap, a credential wins whatever its length, so a number found inside a token can't leave the rest of the token behind. Otherwise the longer wins.
- **No NER model.** Presidio runs on a regular-expression tokenizer, which keeps Hindi words whole: context words still count, but nothing is loaded and nothing is downloaded. spaCy's tokenizer took quadratic time over long runs of punctuation (37 s for 120k characters of "a:a:…"). A 200k-character Transcript takes under a second, and a million characters dense with identifiers about 9 s, in a worker thread so live audio never waits.
- **Placeholders, not masks** (`app.privacy.redaction`). Each distinct value becomes `<PHONE_1_k7>`, `<EMAIL_2_k7>` and so on, tagged with two random characters drawn for each request. A value is the same value in any format: one phone number written "+91 98765 43210", "9876543210" and "98765-43210" is one placeholder (its national digits), and an address in any case is one. The same value gets the same placeholder across the system prompt and prompt of one request, so the model can still tell two numbers apart and refer to each.
  - What the model writes comes back with the values restored, each as first written, so answers, quotes and Claims read exactly as before.
  - A placeholder is recognised however the model writes it back: in any case, in any brackets or none, self-closed, HTML-escaped or JSON-escaped ("phone_1_k7", "{PHONE_1_k7}", "<PHONE_1_k7/>", "&lt;PHONE_1_k7&gt;"). One that matches no value, or carries no tag or another request's, reads "[withheld]", so no placeholder text reaches a reader.
  - People's text is never rewritten. Someone who types "<PHONE_1>" into a meeting sends exactly that to the model, and gets "[withheld]" back for it: only this request's tag is restored, and nobody in the meeting sees it.
  - A credential is never restored: it reads "[credential withheld]". Its value isn't kept either: each one is a fresh placeholder with nothing behind it.
  - An identifier the model wrote out itself, one that was in no input (an invented phone number, a remembered key), reads "[withheld]". One the input held in another format is no invention and stays: "98765 43210" for "+91 98765 43210", digits for a spoken number, an address in other case. "In the input" means equal to a value, number or digit-bearing word there, in the same canonical form (letters and digits only, and a long number's last 10 digits), looked up in a set: an invented number whose digits happen to sit inside a longer order number is still an invention.
  - When checking what the model wrote, its placeholders are hidden from detection, so "PHONE" in one is no context word for a number beside it.
- **A second, independent look before anything leaves** (`app.privacy.egress`). After the detectors, the redacted text is checked again with plain patterns and checksums: no Presidio, no scores, no context words. It looks for card numbers (Luhn, with a card network's prefix), Aadhaar numbers (Verhoeff), email addresses and the main vendor key formats. Anything it finds is replaced like the rest, so nothing leaks and the answer still reads right. It is also logged as an error by kind, never by value, because each catch is a gap in detection to close.
  - Streams are restored a sentence at a time. Speech is cut into sentences anyway, so the voice starts no later. A stretch of 600 characters with no sentence end is cut at a space before anything that may be the start of a placeholder or a number.
- **Where:**
  - **Model and decision requests:** `llm.RedactingModel`, `RedactingStreaming` and `RedactingDecisions` sit inside the guardrails (ADR 0016), applied by `llm.Gateway` to every model it hands out, fakes in tests included, under `privacy.POLICY` (ADR 0024). Every part of a request is redacted: system prompt and prompt, and a decision's state, instructions and criteria. What comes back is restored for the audience of the model's role. Guardrails and every check after them read restored text. Redaction runs within a deadline (10 s; 2 s for a spoken answer); past it the request fails and nothing is sent.
  - **Web search queries:** a query with any identifier the policy blocks there, a placeholder or a withheld marker is refused before it reaches TinyFish (`privacy.may_go`).
  - **Keyterms:** the same check (`privacy.may_go`). Keyterms go to Sarvam as a URL parameter, the only way its streaming API takes them.
- **Zero Data Retention at OpenRouter.** Every answer, stream and decision request asks for `data_collection: "deny"` and `zdr: true`, so it goes only to providers that neither train on it nor keep it. Sonnet 5.5 and Haiku 5.5 have such endpoints that enforce a JSON schema; the decisions endpoint accepted the preferences for Liquid D1.3 Ultra and Gemini Decision 2 (tried December 2026).
- **Not redacted:**
  - **Audio to Sarvam:** speech can't be redacted before it is transcribed.
  - **Transcript text to Sarvam's transliteration:** Sarvam heard the same words.
  - **Files to AWS:** our own account, in `ap-south-1`.
  - These processors, and OpenRouter's providers, are named in the Disclosure Notice ("…processed by third-party AI services to transcribe and answer") and need DPAs.

## Why

- **The vendor boundary is the risk.** A meeting can carry an account number read out for a refund, a phone number, or a key pasted into a Material. None of these is needed to answer a question or check a Claim, and each would sit in a provider's logs.
- **A maintained engine instead of hand-built patterns.** Presidio gives checksums (Luhn, Verhoeff), context scoring, overlap resolution, and India's identifier formats. detect-secrets tracks vendor key formats. CoCall adds only what neither covers.
- **Redacting names would break the product.** Answers, Claims, the amount guardrail and the Verifier are about who said what, at what price, for which company. Presidio's NER models are also about 500 MB, take tens of milliseconds per call, and recognise Hindi and Hinglish names poorly (security review F6).
- **Restoring keeps answers useful.** A Panel Ask for "the escalation number in the contract" still gets the number. Only the provider doesn't see it.

## Consequences

- A false positive (an order id read as a phone number) costs only the model seeing a placeholder for that number. It is restored in the answer.
- A model that writes a placeholder with a space and no underscore ("PHONE 1") leaves that text as written: "Card 1" is too common in real slides to read as a placeholder. Every other form is recognised.
- What no pattern can find still leaves: a secret described rather than written ("my dog's name and birth year"), a name, a home address. Names are what the product is about; an address is business content in a proposal.
- A credential false positive costs more than an identifier's: it reads "[credential withheld]" in the answer. That is why the random-token rule is strict, and why a link's path never counts.
- **How detection is held to this** (`tests/privacy`):
  - a labelled corpus of meeting lines in English, Hindi and Hinglish, with transcription's quirks (`corpus.py`), at least 20 lines for every kind (synthetic values that pass each kind's checksum). Each kind is measured on its own: every credential, card, Aadhaar, bank account, PAN and passport must be found, at least 95% of each other kind, precision at least 98% for every kind, and its ordinary talk must trip nothing. A failure prints the table of recall and precision by kind, and what was missed or found wrongly;
  - through the model wrappers: a stream split at every position between a placeholder and an identifier restores alike; a detector that raises sends nothing (`ModelError`, the error's type logged, never its message); each audience reads back only its kinds; a placeholder the request never made is withheld however it is written; a structured answer is restored and inspected at every depth of lists and objects;
  - generated tests (Hypothesis): phone and card numbers in any script, spoken, or split by invisible characters, emails spelt any way, and vendor keys must never survive. A placeholder in any wrapping must come back;
  - text built to make a pattern hang, which must not;
  - a speed budget for a million characters.
- New identifier kinds are one recognizer in `app.privacy.detection`, with 20 corpus lines that find it and one of ordinary talk it mustn't trip. A miss or false alarm seen in the wild becomes a corpus line first.
