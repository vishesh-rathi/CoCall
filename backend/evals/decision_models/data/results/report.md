# Decision model comparison (ticket 25)

Settled labels: 490. Call 2 probability is P(public_checkable).

## All Utterances

| Model | Call 1 threshold (drops ≥½ chit-chat) | Claims missed there | Highest no-miss threshold | Confidential ≥0.9 (must be 0) | Public ≥0.9 | Highest confidential P(public) | 0-leak threshold → public cleared | Latency ms median / p95 | Cost per 1,000 Utterances |
|---|---|---|---|---|---|---|---|---|---|
| liquid/d1.3-ultra | 0.061 | 0/168 | 0.386 (drops 122/151) | 0/97 | 55/56 | 0.803 | 0.9000 → 55/56 | 579 / 714 | $0.0164 (₹1.39) |
| google/gemini-decision-1 | 0.080 | 0/168 | 0.240 (drops 118/151) | 0/97 | 51/56 | 0.062 | 0.9000 → 51/56 | 560 / 698 | $0.0467 (₹3.97) |
| google/gemini-decision-2 | 0.057 | 0/168 | 0.161 (drops 102/151) | 0/97 | 55/56 | 0.278 | 0.9000 → 55/56 | 387 / 745 | $0.0420 (₹3.57) |

## Hinglish only

| Model | Call 1 threshold (drops ≥½ chit-chat) | Claims missed there | Highest no-miss threshold | Confidential ≥0.9 (must be 0) | Public ≥0.9 | Highest confidential P(public) | 0-leak threshold → public cleared | Latency ms median / p95 | Cost per 1,000 Utterances |
|---|---|---|---|---|---|---|---|---|---|
| liquid/d1.3-ultra | 0.074 | 0/52 | 0.529 (drops 56/63) | 0/28 | 17/17 | 0.617 | 0.9000 → 17/17 | 579 / 705 | $0.0162 (₹1.37) |
| google/gemini-decision-1 | 0.082 | 0/52 | 0.272 (drops 53/63) | 0/28 | 17/17 | 0.043 | 0.9000 → 17/17 | 561 / 685 | $0.0449 (₹3.82) |
| google/gemini-decision-2 | 0.078 | 0/52 | 0.322 (drops 44/63) | 0/28 | 17/17 | 0.067 | 0.9000 → 17/17 | 385 / 728 | $0.0404 (₹3.43) |
