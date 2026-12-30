# Subject gate on google/gemini-decision-2

100 would-be Corrections; 0 not judged.
Latency median / p95: 409 / 766 ms.
Highest "different" probability: 0.860; at a threshold just above it, 37 of
50 real Corrections are kept. Lowest "same": 0.252.

| Threshold | False Corrections let through (of 50) | Real Corrections lost (of 50) |
|---|---|---|
| 0.05 | 19 | 0 |
| 0.10 | 12 | 0 |
| 0.20 | 9 | 0 |
| 0.30 | 6 | 1 |
| 0.40 | 4 | 1 |
| 0.50 | 3 | 4 |
| 0.60 | 3 | 5 |
| 0.70 | 3 | 7 |
| 0.80 | 2 | 12 |
| 0.90 | 0 | 17 |
| 0.95 | 0 | 33 |

Wrong at 0.9:

- `s-099` lost, p=0.252, en, same: Blended rate USD 34 vs $28.
- `s-048` lost, p=0.412, hinglish, same (hard): Same metric; H1 FY27 is the current period in a Dec 2026 call; 91.4% vs 98%.
- `s-027` lost, p=0.471, te, same (hard): Telugu Claim of 12 languages vs 8 + English (9).
- `s-043` lost, p=0.495, en, same: Certified Salesforce headcount 650 vs 1,200; engineers ≈ consultants here.
- `s-069` lost, p=0.553, en, same (hard): ₹21,600/year = ₹1,800/month, not ₹1,500; needs unit conversion.
- `s-093` lost, p=0.619, hinglish, same: Same business-loan processing fee, 2% vs 1%; Hindi passage.
- `s-041` lost, p=0.632, en, same (hard): Glucomet XR 500 is the company's metformin ER 500 mg; 24 vs 36 months.
- `s-079` lost, p=0.719, en, same: Onboarding is paid unless the contract exceeds ₹25 lakh.
- `s-016` lost, p=0.753, hinglish, same: Current AUM ₹3,840 cr vs >₹5,000 cr.
- `s-097` lost, p=0.758, en, same: MOQ 2,000 pieces vs 500 units.
- `s-017` lost, p=0.768, en, same: Growth plan is capped at 100,000 calls; Claim says unlimited.
- `s-068` lost, p=0.793, hinglish, same (hard): FY26 = FY2025-26; revenue ₹310 cr vs ₹250 cr; Hindi passage.
- `s-013` lost, p=0.850, en, same: 780 vs 1,200 hospitals.
- `s-083` lost, p=0.875, en, same: Branch count 85 vs 120.
- `s-063` lost, p=0.877, en, same: Level 3 vs Level 5.
- `s-033` lost, p=0.889, en, same: Same claim type; 15 working days vs 7 days.
- `s-076` lost, p=0.891, kn, same (hard): Kannada Claim; trial 14 vs 30 days.
