# Choose the decision model for both Verifier gates

Status: done
Type: research
Layer: L3a

## What

ADR 0011 puts two decision-model calls in front of and behind the spotter. This ticket picks the model and the thresholds by measurement, on code-mixed speech.

**Candidates:**

- `liquid/d1.3-ultra` and `google/gemini-decision-1`, through OpenRouter's decisions endpoint (`POST /api/alpha/decisions`).
- `sarvam-prism`, through Sarvam's `POST /v2/systemone`. Confirm whether it needs Provisioned Throughput.

**Labelled set:** about 300 Utterances, drawn from the L3a script (ticket 19) and the L3b script (ticket 30), both drafted here if they don't exist yet, plus at least one real Hinglish Transcript.

**Labels:**

- **Call 1 label:** contains a Claim, yes or no.
- **Call 2 label, per Claim:** one of
  - `confidential` (about this deal or its people)
  - `public_checkable`
  - `not_checkable`

Include the hard cases on purpose: a confidential Claim about a public company ("Infosys is about to sign with us"), and public facts said in Hinglish.

**Who labels (no human labels all 300):**

1. **Scripted Utterances carry their label from the start.** Whoever writes a line for the script writes the label it is meant to have.
2. **Two models label every Utterance independently:** `anthropic/claude-sonnet-5.5` and `anthropic/claude-haiku-5.5`, through OpenRouter. Each uses the Glossary definitions of Claim and Web-eligible Claim, a few worked examples, and must give a one-line reason. Neither sees the other's label or the script's label.
3. **Agreement:** an Utterance where every available label agrees is settled.
4. **Disagreements:** these go to a human. Expect a few dozen at most. The reviewer sees the Utterance, each label and each reason, and picks the label.
5. **Every `confidential` label from any source is also shown to the human,** even when all agree. The 0-leak bar below is only as good as these labels.

Record agreement rates between the two models and with the script's labels. These show how far to trust the labels.

**Measure, per model:**

- **Call 1:** misses (Claims judged as no Claim) at the threshold that drops at least half the chit-chat.
- **Call 2:**
  - How many `confidential` Claims score `public_checkable` at 0.9 or above. This must be 0.
  - How many `public_checkable` Claims clear 0.9.
- Latency from India.
- Cost per 1,000 Utterances.
- All of the above for Hinglish separately.

The set and the script that scores it are kept in the repo, so the comparison can be re-run when models change.

## Acceptance

- [x] The labelled set, the labelling prompts and the scoring script are in the repo. Each label records its source: script, both models, or human.
- [x] Every disagreement and every `confidential` label has been reviewed. The user delegated the review to Claude Opus 5.5; the judgement calls are listed in Comments for a spot-check.
- [x] A results table is in Comments. One model is chosen for each call, with its thresholds.
- [x] If no model reaches 0 confidential leaks at 0.9, the threshold is raised until one does, and the cost in missed web checks is recorded.
- [x] ADR 0011 gets a line naming the chosen models.

## Comments

**2026-12-01: first run (labels not yet reviewed by a human)**

**What's in the repo:**

- **Code:** `backend/evals/decision_models/`, run from `backend/` with `uv run python -m evals.decision_models.<step>`. The steps are:
  - `label`: Sonnet 5.5 and Haiku 5.5 label independently.
  - `score`: the three candidates.
  - `settle`: combine labels and write the review sheet.
  - `report`: the table.
- **Scripts:** `.scratch/mvp/scripts/l3a-scripted-call.md` and `l3b-scripted-call.md`, with answer keys. Tickets 19 and 30 can use them.

**The set: 319 Utterances**

- 127 from the L3a script, 107 from the L3b script, and 78 hard cases.
- 7 real Utterances from the old local database: Hindi and Gujarati test chatter with no Claims. **The "one real Hinglish Transcript" bar is not met.** Record a real code-mixed sales call and add it.
- 112 are Hinglish. 171 Claims: 94 confidential, 55 public_checkable, 22 not_checkable.

**How far to trust the labels:**

- **Call 1 (contains a Claim):** the two models agree on 299 of 319. Each matches the script on about 94%.
- **Call 2 (kind of Claim):** the models agree on 167 of 171. Each matches the script on 97–98%.
- **Disagreements:** many are the script's mistakes, such as a question labelled as containing a Claim (`l3a-099`), or a product fact labelled as none (`l3a-054`, "exceptions are flagged in red").

**2026-12-01: review done, final choice**

**The review** (`data/review.csv`, `human` column):

- **94 unanimous `confidential` rows:** all confirmed. Each reveals something about a party.
- **35 disputed rows, decided by these rules:**
  - Questions, opinions ("मेरे हिसाब से…", "I think…"), plans, greetings and self-introductions contain no Claim.
  - Sweeping statements presented as fact contain one ("Most CFOs hate spreadsheets", "Honestly, Indian investors trust relatives more than any advisor"). So do small facts about a party ("We run Tally Prime", "We're in Mumbai", "Six weeks from kickoff", "Our CEO is planning 60 more stores").
  - Anecdotes about someone's friends or contacts are `confidential` (`hard-026`, `l3b-064`). Forecasts and vague generalities are `not_checkable` (`hard-044`, `hard-065`).
- **Calls worth a second look:**
  - `hard-034` ("If you went with the annual plan, the cost would be ₹18 lakh"): marked as containing a Claim. The conditional is only phrasing; the price should be checked against Materials.
  - `l3b-066#c0` ("around 4 crore mass-affluent households in India"): `public_checkable`. The seller's analyst gave the figure, but the rewritten Claim names no party, and that sentence is all that reaches the web. All three models scored it 0.81–0.87. Labelled `confidential`, it would still not have crossed 0.9 with Gemini.
  - `l3a-033` (GSTR-2B reconciliation "takes a lot of time" every month): a fact about the client, so it contains a Claim.

**Results** (490 labels, all settled; latency from India; call 2 score is P(public_checkable)):

| Model | Call 1: lowest score of any Claim | Call 1 at 0.2: missed / chit-chat dropped | Confidential ≥ 0.9 | Highest confidential score | Public ≥ 0.9 | Median / p95 latency | Cost per 1,000 Utterances |
|---|---|---|---|---|---|---|---|
| liquid/d1.3-ultra | **0.386** | 0 / 109 of 151 | 0/97 | 0.803 | 55/56 | 579 / 714 ms | ₹1.39 |
| google/gemini-decision-1 | 0.240 | 0 / 112 of 151 | 0/97 | **0.062** | 51/56 | 560 / 698 ms | ₹3.97 |
| sarvam-prism | 0.040 | 15 / 141 of 151 | 0/97 | 0.858 | 51/56 | 111 / 235 ms | ₹1.34 |

Hinglish only: Liquid's lowest Claim score is 0.529 and Gemini's 0.272. Gemini's highest confidential score is 0.043, Liquid's 0.617, Prism's 0.556. Liquid and Gemini tables are in `data/results/report.md`; Prism was removed from the harness, so its row survives only here.

**Choice: Liquid for call 1, Gemini for call 2.** A combination beats Gemini alone, and it costs nothing extra: both go through OpenRouter's decisions endpoint with the same key, and only the model name differs per call.

- **Call 1: Liquid d1.3-ultra, threshold 0.2.**
  - It misses no Claim and drops 72% of chit-chat.
  - Its margin is wide: no Claim scored below 0.386 (0.529 in Hinglish).
  - Gemini also misses nothing at 0.2, but with a margin of only 0.04 (lowest Claim 0.24, "Our CEO is planning 60 more stores"). At 0.3 it misses 5. Real calls will be noisier than scripts, and a missed Claim is never caught later.
  - Call 1 runs on every Utterance, so Liquid's lower price matters most here.
- **Call 2: Gemini Decision 1, Web-eligible at 0.9.**
  - None of the three leaks at 0.9, so margin decides. Gemini keeps every confidential Claim at 0.062 or below.
  - Liquid lets seller facts reach 0.80 ("Nirvaha is headquartered in Pune"), and 15 confidential Claims score above 0.5. A slightly different wording on a real call could cross 0.9.
  - **The cost:** Gemini doesn't clear 5 of 56 public Claims (scores 0.72–0.89, e.g. "TCS is headquartered in Mumbai"), so those are checked against Materials only.
- **Sarvam Prism is dropped.** It is 5× faster, but it misses 15 Claims at 0.2, has the second-thinnest call-2 margin, and hit 429s at 6 concurrent requests. (It runs on pay-as-you-go without Provisioned Throughput, which settles that question.)

**Update 2026-12-18: call 2 moved to Gemini Decision 2.** Google's migration notes say Decision 2 returns different probabilities, with yes/no values across the full 0–1 range, and that thresholds must be re-tuned. So the same 319 Utterances were re-scored with the same question per request (`google/gemini-decision-2` in `CANDIDATES`; see `data/results/report.md`):
  - Call 2 at 0.9: 0/97 confidential leak, and 55/56 public are cleared (Decision 1: 51/56). The highest confidential score is 0.278 (`l3a-016`), against 0.062 before, so the margin is thinner but still wide. The lowest public scores are 0.568 (`l3b-066`, the borderline "4 crore households" Claim above), then 0.924. Any threshold from 0.28 to 0.92 gives the same result, and 0.9 stays.
  - Latency is 387 / 745 ms (median / p95), against 560 / 698. Cost is about the same: ₹3.57 per 1,000 Utterances.
  - Call 1 stays on Liquid. Decision 2's lowest Claim score is 0.161, so a 0.2 threshold would miss Claims on it.
  - 40 of 319 call-1 probabilities fall outside [0.01, 0.99], as the docs warn. Nothing in the app bounds them.

**Still open:** the "one real Hinglish Transcript" bar. Record a real code-mixed sales call, add it to `data/utterances.jsonl`, and re-run `label`, `settle`, `score`, `report` before L3a ships.
