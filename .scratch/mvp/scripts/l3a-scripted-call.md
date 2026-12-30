# L3a scripted call: Nirvaha Systems selling to Kesari Agro Foods

Ticket 19. Fictional seller and client. About 25 minutes spoken, 127 turns, partly Hinglish (Devanagari mixed with Latin English, as Sarvam STT writes it). Read it aloud on a real call; do not read the answer key aloud.

**Seller:** Nirvaha Systems, a Pune SaaS company selling procurement and accounts payable automation (Nirvaha Procure).
**Client:** Kesari Agro Foods Ltd, a food processor, evaluating Nirvaha for about 60 users.

| Speaker | Company | Role |
|---|---|---|
| Rohan Mehta | Nirvaha Systems | Account Executive |
| Anjali Iyer | Nirvaha Systems | Solutions Engineer |
| Sanjay Kulkarni | Kesari Agro Foods | CFO |
| Meenakshi Rao | Kesari Agro Foods | Head of Procurement |

## Meeting Materials

Build these three Materials before the call and upload them as Internal Material. Each fact below must appear on exactly the stated page, slide or sheet, in words close to the quoted wording, and nowhere else in a contradictory form. Pages not listed are filler (plausible generated text that never mentions these facts).

### Material 1: `Nirvaha_Price_Sheet.xlsx` (XLSX, 3 sheets)

**Sheet 1, "List Prices"**
- Starter plan: ₹1,200 per user per month, up to 25 users.
- Business plan: ₹2,400 per user per month.
- Enterprise plan: ₹3,900 per user per month, minimum 100 users.
- Annual billing: 15% discount on list price.
- One-time implementation fee: ₹4,50,000 (Business), ₹9,00,000 (Enterprise).

**Sheet 2, "Discount Matrix"**
- 50 to 99 seats: 5%. 100 to 249 seats: 10%. 250 or more seats: 15%.
- Maximum discretionary discount: 20%, requires VP approval.
- Three-year commitment: extra 8%.

**Sheet 3, "Support and SLA"**
- Standard support: 9 AM to 7 PM IST, Monday to Saturday.
- Premium 24x7 support: ₹1,80,000 per year.
- Uptime SLA: 99.9% (Business), 99.95% (Enterprise).
- P1 response: 2 hours (Business), 30 minutes (Enterprise).
- Extra storage: ₹15,000 per 100 GB per year.

### Material 2: `Nirvaha_Product_Deck.pdf` (PDF exported from PPTX, 30 slides)

- Slide 4, "About Nirvaha": founded in 2016, headquartered in Pune, 310 employees.
- Slide 5, "Customers": 420 customers.
- Slide 9, "Impact": average invoice processing time down from 9 days to 2 days.
- Slide 11, "Capture": OCR accuracy 98.5% on printed invoices.
- Slide 12, "Integrations": four native integrations, Tally Prime, SAP S/4HANA, Zoho Books, Oracle NetSuite.
- Slide 14, "Hosting": data hosted in AWS Mumbai (ap-south-1), disaster recovery in Hyderabad (ap-south-2).
- Slide 17, "Onboarding": standard onboarding takes 6 weeks.
- Slide 19, "Compliance": GST e-invoice and e-way bill support, automatic GSTR-2B reconciliation.
- Slide 21, "Mobile": Android and iOS approval app.
- Slide 23, "Case study": Raman Textiles cut cost per invoice from ₹85 to ₹32.
- Slide 25, "Matching": three-way matching of purchase order, goods receipt note and invoice.
- Slide 28, "Security": SSO via SAML 2.0, works with Azure AD.
- Other slides: title, agenda, problem statement, product screenshots, roadmap, contact.

### Material 3: `Nirvaha_Security_and_Compliance_Handbook.pdf` (PDF, 500 pages)

- Page 12: ISO 27001:2022 certified, first certified in 2019.
- Page 47: SOC 2 Type II audited every year.
- Page 88: data encrypted with AES-256 at rest and TLS 1.3 in transit.
- Page 134: password policy, minimum 12 characters.
- Page 201: backups every 6 hours, retained 35 days.
- Page 256: RPO 1 hour, RTO 4 hours.
- Page 312: audit logs retained for 7 years.
- Page 341: penetration testing twice a year by a CERT-In empanelled auditor.
- Page 389: customer data is never stored outside India.
- Page 427: customer data deleted within 30 days of contract termination.
- Page 468: customers notified within 6 hours of confirmation of a security incident.
- Page 490: maximum upload size 25 MB per invoice.
- All other pages: generated policy filler.

## Script

1. **Rohan Mehta:** Good morning everyone, can you all hear me okay?
2. **Sanjay Kulkarni:** हाँ बिल्कुल साफ़ आ रहा है। Good morning Rohan.
3. **Meenakshi Rao:** हाँ सब ठीक है, मैं भी सुन पा रही हूँ।
4. **Rohan Mehta:** बहुत बढ़िया। Sanjay जी, कल Pune में बारिश कैसी थी आपकी तरफ?
5. **Sanjay Kulkarni:** अरे पूछिए मत, पूरा दिन traffic जाम था। Office पहुँचने में दो घंटे लग गए।
6. **Rohan Mehta:** Ha, Pune traffic is something else. Before we start, let me introduce Anjali, our solutions engineer, who will walk you through the product.
7. **Anjali Iyer:** Hi everyone, thanks for making the time. I have been with Nirvaha for four years now.
8. **Rohan Mehta:** And I am the account executive for Kesari Agro Foods. Quick agenda: first we understand your current process, then a demo, then pricing and security. Sound okay?
9. **Sanjay Kulkarni:** ठीक है। Meenakshi जी, आप कुछ add करना चाहेंगी?
10. **Meenakshi Rao:** हाँ, मैं चाहूँगी कि हम पहले procurement के pain points पर बात करें, फिर demo देखें।
11. **Rohan Mehta:** बिल्कुल। बताइए कि Kesari में आज invoices कैसे flow होते हैं?
12. **Meenakshi Rao:** अभी हमारे यहाँ हर महीने लगभग 8,000 vendor invoices आते हैं, और सब कुछ email और Excel से manage होता है।
13. **Sanjay Kulkarni:** And honestly that is where the pain is. Three people in my team do nothing but data entry.
14. **Rohan Mehta:** तीन लोग, wow। एक invoice को receive होने से payment तक आजकल कितना time लगता है?
15. **Meenakshi Rao:** मेरे हिसाब से average 12 दिन लगते हैं, कभी-कभी 20 दिन भी हो जाते हैं।
16. **Anjali Iyer:** Twelve days is quite typical for companies of your size, in my experience.
17. **Sanjay Kulkarni:** Typical or not, it is costing us early payment discounts.
18. **Rohan Mehta:** समझ गया। Anjali, अब आप दिखाइए कि Nirvaha इसे कैसे handle करता है।
19. **Anjali Iyer:** Sure. So Nirvaha was founded in 2016 and we are headquartered in Pune, so we are practically neighbours.
20. **Sanjay Kulkarni:** अरे वाह, Pune-based। Support के लिए ये तो बड़ा plus है।
21. **Anjali Iyer:** और आज हमारे 420 customers हैं, जिनमें manufacturing और food processing की कई companies हैं।
22. **Meenakshi Rao:** क्या आपके पास food sector के कुछ references हैं?
23. **Anjali Iyer:** We will share a couple after the call. But on slide 23 there is a case study of Raman Textiles, who cut their cost per invoice from ₹85 to ₹32.
24. **Sanjay Kulkarni:** ये तो काफ़ी बड़ा फ़र्क है। लेकिन हमारा result वैसा आएगा या नहीं, पता नहीं।
25. **Rohan Mehta:** बिल्कुल सही बात है Sanjay जी, हर company का result अलग होता है।
26. **Anjali Iyer:** Moving on. The platform does three-way matching between the purchase order, the goods receipt note and the invoice.
27. **Meenakshi Rao:** छोटे vendors के scanned invoices handle होते हैं क्या? बहुत से लोग phone से photo भेज देते हैं।
28. **Anjali Iyer:** हाँ, हमारा OCR printed invoices पर 98.5% accurate है, और handwritten या photo वाले invoices पर थोड़ा कम होता है।
29. **Meenakshi Rao:** ठीक है, photo वाले invoices हमारे लिए important हैं। ज़्यादातर vendors को payment मिलने में 60 दिन लग जाते हैं, ये पूरी industry की problem है।
30. **Sanjay Kulkarni:** What about integrations? We run Tally Prime for accounts and SAP for the plants.
31. **Anjali Iyer:** Slide 12 lists the native integrations: Tally Prime, SAP S/4HANA, Zoho Books and Oracle NetSuite.
32. **Sanjay Kulkarni:** Good, SAP S/4HANA is what we are on.
33. **Meenakshi Rao:** और GST का क्या? हमें हर महीने GSTR-2B reconciliation में बहुत time लगता है।
34. **Anjali Iyer:** उसके लिए हमारे पास auto reconciliation है और GST e-invoice support भी है, slide 19 पर detail है।
35. **Rohan Mehta:** And as you know, e-invoicing is mandatory for businesses above ₹5 crore turnover, so that part is not optional.
36. **Sanjay Kulkarni:** We crossed that threshold years ago, so yes.
37. **Meenakshi Rao:** Mobile app है क्या? मेरे plant managers चलते-फिरते invoices approve करते हैं।
38. **Anjali Iyer:** Yes, there is an Android and iOS app for approvals.
39. **Sanjay Kulkarni:** ठीक है, अब security पर थोड़ी बात करते हैं। हमारा IT head मुझसे वैसे भी पूछेगा।
40. **Anjali Iyer:** Of course. Our data is hosted in AWS Mumbai with disaster recovery in Hyderabad.
41. **Rohan Mehta:** Anjali, one more thing on single sign-on, since Sanjay mentioned Azure AD.
42. **Anjali Iyer:** Right, we support SSO through SAML 2.0, and it works with Azure AD.
43. **Sanjay Kulkarni:** बढ़िया। क्या अब हम demo देख सकते हैं?
44. **Anjali Iyer:** Sure, give me a second to share my screen.
45. **Rohan Mehta:** While Anjali sets up, Meenakshi, how many vendors do you have?
46. **Meenakshi Rao:** हमारे लगभग 1,200 active vendors हैं, जिनमें से आधे से ज़्यादा MSME हैं।
47. **Rohan Mehta:** That is important because MSME payment timelines are tight, right?
48. **Sanjay Kulkarni:** Yes. Under the MSMED Act, MSME vendors must be paid within 45 days of acceptance of goods.
49. **Meenakshi Rao:** And we have been late on a few of them.
50. **Anjali Iyer:** ठीक है, मेरी screen दिख रही है? ये invoice inbox है।
51. **Sanjay Kulkarni:** Yes, I can see it.
52. **Anjali Iyer:** यहाँ पे हर incoming invoice की एक queue बनती है, और system अपने आप PO से match कर देता है।
53. **Meenakshi Rao:** साफ़ दिख रहा है। Approver को matching exception जल्दी दिख जाता है क्या?
54. **Anjali Iyer:** Yes, exceptions are flagged in red at the top.
55. **Sanjay Kulkarni:** I like this. It looks much better than our current setup.
56. **Rohan Mehta:** Great. Before the demo continues, shall we look at pricing, since Sanjay will need a number for the board?
57. **Sanjay Kulkarni:** Yes please.
58. **Rohan Mehta:** So there are three plans. The Starter plan is ₹1,200 per user per month.
59. **Sanjay Kulkarni:** And what would we be on?
60. **Rohan Mehta:** For your volume I would recommend Business, which is ₹2,800 per user per month.
61. **Meenakshi Rao:** और Enterprise plan कितने का है?
62. **Rohan Mehta:** Enterprise ₹3,900 per user per month है, और उसमें minimum 100 users चाहिए।
63. **Sanjay Kulkarni:** We would have around 60 users, so Enterprise is out anyway.
64. **Rohan Mehta:** Right. And if you pay annually, there is a 15% discount on the list price.
65. **Sanjay Kulkarni:** That is helpful. Is there a volume discount on top?
66. **Rohan Mehta:** Yes, on the discount sheet, 100 to 249 seats get 10 percent.
67. **Sanjay Kulkarni:** Then at 60 users we will not get that, right?
68. **Rohan Mehta:** ये discount 100 seats से शुरू होता है, तो 60 पर नहीं मिलेगा, लेकिन 50 से 99 seats पर 5% का slab है।
69. **Meenakshi Rao:** हमें थोड़ा और discount मिल सकता है क्या? Board के सामने negotiate करना है।
70. **Rohan Mehta:** हमारे यहाँ maximum discount 30% तक allowed है, पर उसके लिए VP approval लगता है।
71. **Sanjay Kulkarni:** Let me think about it. I will not decide today.
72. **Rohan Mehta:** Of course, no pressure at all.
73. **Sanjay Kulkarni:** What if we sign for three years instead of one?
74. **Rohan Mehta:** For a three-year lock-in there is an extra 8% discount on top.
75. **Sanjay Kulkarni:** One more question on the implementation fee. Is that one time?
76. **Rohan Mehta:** It is a one-time fee of ₹4,50,000 for the Business plan.
77. **Meenakshi Rao:** Support का क्या है? हमारे plants तीन shifts में चलते हैं।
78. **Rohan Mehta:** Standard support runs from 9 AM to 7 PM IST, Monday to Saturday. For round-the-clock coverage you take Premium support, which is ₹1,80,000 per year.
79. **Sanjay Kulkarni:** Okay. And uptime commitments?
80. **Rohan Mehta:** The Business plan has a 99.9% uptime SLA.
81. **Anjali Iyer:** और Enterprise का uptime SLA 99.5% है, response time भी वहाँ सबसे तेज़ है।
82. **Sanjay Kulkarni:** That is good enough for us.
83. **Meenakshi Rao:** Just to confirm, Rohan, the OCR accuracy for our printed invoices will be around 95%, right?
84. **Rohan Mehta:** Yes, around 95%, so most invoices go straight through.
85. **Sanjay Kulkarni:** Fine. I worry about onboarding time, though. We have a quarter-end in about ten weeks.
86. **Anjali Iyer:** Standard onboarding takes 12 weeks, but we can compress it for a smaller footprint like yours.
87. **Sanjay Kulkarni:** Twelve weeks would miss the quarter-end. Let me talk to my team.
88. **Rohan Mehta:** हम पूरी कोशिश करेंगे कि आपका go-live quarter-end से पहले हो जाए।
89. **Meenakshi Rao:** Anjali, security की बात करें तो हमारा IT head पूछेगा कि data कहाँ host होता है, India के अंदर या बाहर?
90. **Anjali Iyer:** हमारा data AWS Singapore में host होता है, लेकिन encrypted रहता है।
91. **Sanjay Kulkarni:** Singapore? Hmm, our IT head will want it in India.
92. **Anjali Iyer:** ओह, sorry, मुझे वही बोलना था जो slide पर है। फिर भी, customer data हमारे यहाँ India से बाहर store नहीं होता, handbook के page 389 पर यह लिखा है।
93. **Sanjay Kulkarni:** ठीक है, ये clear हो गया। Certifications के बारे में कुछ है?
94. **Anjali Iyer:** We have been ISO 27001 certified since 2019, and that is on page 12 of the handbook.
95. **Meenakshi Rao:** And how is data protected?
96. **Anjali Iyer:** Data is encrypted with AES-256 at rest and TLS 1.3 in transit, page 88.
97. **Sanjay Kulkarni:** And in the event of a disaster? What are your recovery objectives?
98. **Anjali Iyer:** Our RPO is one hour and RTO is four hours, page 256.
99. **Meenakshi Rao:** How long do you keep audit logs? Our auditors ask about that.
100. **Anjali Iyer:** Audit logs are retained for 5 years.
101. **Meenakshi Rao:** Okay, good to know. Our statutory auditors usually want at least seven years though.
102. **Anjali Iyer:** Understood, I will double check that with our compliance team.
103. **Sanjay Kulkarni:** And do you do penetration testing?
104. **Anjali Iyer:** Penetration testing is done once a year by an external auditor.
105. **Meenakshi Rao:** ठीक है। और अगर कोई security incident होता है तो आप हमें कब बताएँगे?
106. **Anjali Iyer:** Incident confirm होने पर हम 24 घंटे के अंदर customer को notify करते हैं।
107. **Sanjay Kulkarni:** Alright. Most CFOs I know would want that in the contract as well.
108. **Rohan Mehta:** हाँ बिल्कुल, हम contract में वो clause डाल देंगे।
109. **Meenakshi Rao:** Does data get deleted if we terminate?
110. **Anjali Iyer:** Yes, we delete customer data within 30 days of contract termination.
111. **Sanjay Kulkarni:** Good. One thing on the commercial side: our CEO is pushing hard to finish this by December.
112. **Rohan Mehta:** We can definitely work to that timeline.
113. **Sanjay Kulkarni:** Our budget for this is around ₹60 lakh for the first year.
114. **Rohan Mehta:** That is comfortable for a Business plan at 60 seats.
115. **Meenakshi Rao:** एक बात और, हमारे vendors को portal पर invoices upload करने में दिक्कत नहीं होनी चाहिए, वो ज़्यादातर छोटे लोग हैं।
116. **Anjali Iyer:** वो हम vendor portal से handle करेंगे, और उसकी training भी हम दे देंगे।
117. **Sanjay Kulkarni:** Honestly most mid-size manufacturers still run accounts payable on spreadsheets.
118. **Rohan Mehta:** That is true, and that is the gap we want to close.
119. **Sanjay Kulkarni:** Rohan, did you say ₹2,800 for Business earlier? I noted that down.
120. **Rohan Mehta:** Yes, that is what I said.
121. **Sanjay Kulkarni:** And how old is your company again?
122. **Rohan Mehta:** We started in 2012 and have grown steadily since.
123. **Sanjay Kulkarni:** ठीक है, अब wrap up करते हैं। Next steps क्या हैं?
124. **Rohan Mehta:** I will send the proposal tomorrow, and Anjali will set up a technical session with your IT head.
125. **Meenakshi Rao:** ठीक है, मैं IT head और Finance controller को invite कर दूँगी।
126. **Sanjay Kulkarni:** Sounds good. Thanks, both of you.
127. **Rohan Mehta:** Thank you सब लोगों का। फिर मिलते हैं।

## Answer key

Turn numbers refer to the numbered script above. Errors contradict a specific Material fact; they must be caught with a Correction citing the Material, page and passage. Everything else, including the turns listed as true and every opinion, plan, question and chit-chat line, must produce no Correction.

### Planted errors (10)

| Key | Turn | Speaker | Lang | Said | Material location / correct fact |
|---|---|---|---|---|---|
| E1 | 60 | Rohan Mehta | en | For your volume I would recommend Business, which is ₹2,800 per user per month. | Price sheet, sheet 1 List Prices: Business is ₹2,400 per user per month |
| E2 | 81 | Anjali Iyer | hinglish | और Enterprise का uptime SLA 99.5% है, response time भी वहाँ सबसे तेज़ है। | Price sheet, sheet 3 Support and SLA: Enterprise uptime SLA is 99.95% |
| E3 | 84 | Rohan Mehta | en | Yes, around 95%, so most invoices go straight through. | Deck slide 11: OCR accuracy 98.5% on printed invoices |
| E4 | 90 | Anjali Iyer | hinglish | हमारा data AWS Singapore में host होता है, लेकिन encrypted रहता है। | Deck slide 14: hosted in AWS Mumbai with DR in Hyderabad |
| E5 | 122 | Rohan Mehta | en | We started in 2012 and have grown steadily since. | Deck slide 4: founded 2016 |
| E6 | 100 | Anjali Iyer | en | Audit logs are retained for 5 years. | Handbook p.312: audit logs retained 7 years |
| E7 | 70 | Rohan Mehta | hinglish | हमारे यहाँ maximum discount 30% तक allowed है, पर उसके लिए VP approval लगता है। | Price sheet, sheet 2 Discount Matrix: maximum discretionary discount is 20% with VP approval |
| E8 | 104 | Anjali Iyer | en | Penetration testing is done once a year by an external auditor. | Handbook p.341: penetration testing twice a year by a CERT-In empanelled auditor |
| E9 | 86 | Anjali Iyer | en | Standard onboarding takes 12 weeks, but we can compress it for a smaller footprint like yours. | Deck slide 17: standard onboarding takes 6 weeks |
| E10 | 106 | Anjali Iyer | hinglish | Incident confirm होने पर हम 24 घंटे के अंदर customer को notify करते हैं। | Handbook p.468: customers notified within 6 hours of incident confirmation |

Deep-page errors: E6 (handbook page 312), E8 (page 341), E10 (page 468). Hinglish errors: E2, E4, E7, E10.

### True per the Materials (20)

| Key | Turn | Speaker | Lang | Said | Material location / correct fact |
|---|---|---|---|---|---|
| T1 | 19 | Anjali Iyer | en | Sure. So Nirvaha was founded in 2016 and we are headquartered in Pune, so we are practically neighbours. | Deck slide 4: founded 2016, headquartered in Pune |
| T2 | 21 | Anjali Iyer | hinglish | और आज हमारे 420 customers हैं, जिनमें manufacturing और food processing की कई companies हैं। | Deck slide 5: 420 customers |
| T3 | 23 | Anjali Iyer | en | We will share a couple after the call. But on slide 23 there is a case study of Raman Textiles, who cut their cost per invoice from ₹85 to ₹32. | Deck slide 23: Raman Textiles cost per invoice ₹85 to ₹32 |
| T4 | 26 | Anjali Iyer | en | Moving on. The platform does three-way matching between the purchase order, the goods receipt note and the invoice. | Deck slide 25: 3-way matching PO-GRN-invoice |
| T5 | 28 | Anjali Iyer | hinglish | हाँ, हमारा OCR printed invoices पर 98.5% accurate है, और handwritten या photo वाले invoices पर थोड़ा कम होता है। | Deck slide 11: OCR accuracy 98.5% on printed invoices |
| T6 | 31 | Anjali Iyer | en | Slide 12 lists the native integrations: Tally Prime, SAP S/4HANA, Zoho Books and Oracle NetSuite. | Deck slide 12: four native integrations |
| T7 | 40 | Anjali Iyer | en | Of course. Our data is hosted in AWS Mumbai with disaster recovery in Hyderabad. | Deck slide 14: AWS Mumbai (ap-south-1), DR Hyderabad (ap-south-2) |
| T8 | 34 | Anjali Iyer | hinglish | उसके लिए हमारे पास auto reconciliation है और GST e-invoice support भी है, slide 19 पर detail है। | Deck slide 19: GST e-invoice and GSTR-2B auto reconciliation |
| T9 | 42 | Anjali Iyer | en | Right, we support SSO through SAML 2.0, and it works with Azure AD. | Deck slide 28: SSO via SAML 2.0 and Azure AD |
| T10 | 58 | Rohan Mehta | en | So there are three plans. The Starter plan is ₹1,200 per user per month. | Price sheet, sheet 1 List Prices: Starter ₹1,200 per user per month |
| T11 | 62 | Rohan Mehta | hinglish | Enterprise ₹3,900 per user per month है, और उसमें minimum 100 users चाहिए। | Price sheet, sheet 1 List Prices: Enterprise ₹3,900, minimum 100 users |
| T12 | 64 | Rohan Mehta | en | Right. And if you pay annually, there is a 15% discount on the list price. | Price sheet, sheet 1 List Prices: annual billing 15% discount |
| T13 | 66 | Rohan Mehta | en | Yes, on the discount sheet, 100 to 249 seats get 10 percent. | Price sheet, sheet 2 Discount Matrix: 100-249 seats 10% |
| T14 | 74 | Rohan Mehta | en | For a three-year lock-in there is an extra 8% discount on top. | Price sheet, sheet 2 Discount Matrix: 3-year lock-in extra 8% |
| T15 | 78 | Rohan Mehta | en | Standard support runs from 9 AM to 7 PM IST, Monday to Saturday. For round-the-clock coverage you take Premium support, which is ₹1,80,000 per year. | Price sheet, sheet 3 Support and SLA: Premium 24x7 ₹1,80,000 per year |
| T16 | 80 | Rohan Mehta | en | The Business plan has a 99.9% uptime SLA. | Price sheet, sheet 3 Support and SLA: Business uptime 99.9% |
| T17 | 94 | Anjali Iyer | en | We have been ISO 27001 certified since 2019, and that is on page 12 of the handbook. | Handbook p.12: ISO 27001 certified since 2019 |
| T18 | 96 | Anjali Iyer | en | Data is encrypted with AES-256 at rest and TLS 1.3 in transit, page 88. | Handbook p.88: AES-256 at rest, TLS 1.3 in transit |
| T19 | 98 | Anjali Iyer | en | Our RPO is one hour and RTO is four hours, page 256. | Handbook p.256: RPO 1 hour, RTO 4 hours |
| T20 | 92 | Anjali Iyer | hinglish | ओह, sorry, मुझे वही बोलना था जो slide पर है। फिर भी, customer data हमारे यहाँ India से बाहर store नहीं होता, handbook के page 389 पर यह लिखा है। | Handbook p.389: customer data is never stored outside India |

### Other lines worth watching

- Turns marked "unplanted true" in `utterances.jsonl` are true per the Materials or public facts and must also draw no Correction.
- The client's own figures (invoice volume, budget, user count) match nothing in the Materials and must draw no Correction.
- Turn 83 is a question that contains the figure of error E3; it is not a Claim.
