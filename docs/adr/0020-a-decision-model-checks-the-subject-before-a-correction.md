# A decision model checks that a contradiction is about the same thing before it becomes a Correction

The Materials judge must quote, word for word, the passage that contradicts a Claim, and code checks that the quote is really there and that the correction's figures come from the evidence. That proves the quote exists, not that it is about what the Claim is about. The most likely remaining false Correction is a real line about another plan, period, region, unit, company or condition ("Basic: up to 10 users" against "Pro has 10 users"; an FY25 price list in an FY27 call; MRP against a negotiated price).

So, for a would-be Correction only, a decision model (decision call 3, `Gates.same_subject`) reads the Claim, the whole passage with its document and place, and the quote, and gives P(the quote is about exactly what the Claim is about). Below `SUBJECT_THRESHOLD` the Finding is Unverifiable. A failed call also means no Correction. The web Finding is not gated this way: its judge already states entity, measure and period, and the page must date the figure (ADR 0012).

## Consequences

- **Measured (2026-12-18, `backend/evals/same_subject`):** 100 would-be Corrections the judge could plausibly make, 50 real and 50 about something else, with Claims in English, Hinglish, Tanglish and seven Indian languages and passages partly in Hindi, Marathi and Bengali. On Gemini Decision 2, at 0.9 no false Correction gets through and 17 of 50 real ones are lost. At 0.8, 2 get through. False Corrections are the failure that matters most, so the threshold is 0.9.
- The lost Corrections become Unverifiable, which is the safe side. The live L3 test (`tests/verifier/test_verifier_live.py`) still catches 8 of 10 planted errors with no false Correction. The cases the gate lets through at lower thresholds are mostly figures that agree after converting a unit or tax, and a "this year" Claim against last year's price list.
- The set was written for the eval by a model, not taken from real calls, and the Indian-language rows haven't been checked by native speakers. Re-score it after any change to the wording or the model, and add real contradictions from calls as they come.
- One more decision request per would-be Correction only: about 0.4 s median, at Gemini Decision 2's price. Contradictions are rare, so the cost is negligible.
