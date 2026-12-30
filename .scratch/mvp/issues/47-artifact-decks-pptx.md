# PPTX Artifacts

Status: done, awaiting acceptance on real calls (45's checks, for decks)
Layer: L5
Blocked by: 45 (started ahead of it at the Owner's request, 18-Dec-2026)

## What

Decks, as ADR 0021 settles them. Deck is enabled in the New Artifact dialog with a slide count (Short up to 6, Standard up to 12, Detailed up to 20) in place of pages, and an optional Outline upload (`.docx`, `.pdf`, `.pptx`, `.md`, `.txt`; 5 MB; 20,000 characters) that hides the Length.

The model returns slides in nine layouts (Section, Bullets, Two columns, Key figures, Chart, Table, Process, Quote, Closing), each with speaker notes and the sources it rests on. A deck planned with more slides than its ceiling fails with a reason; an Outline asking for more than 20 is refused before anything is written. Every text, table cell, key figure and chart value is figure-checked; Unsupported Figures are amber on the slide, noted at its foot and counted on the card.

The renderer (python-pptx) lays out a 16:9 deck in one theme: a Title slide with the byline and the Internal warning, the slides, a Sources slide with the AI note, slide numbers, a fade between slides, native editable charts (bar, column, line, doughnut), and "(continued)" slides for anything longer than its layout fits. Revisions rebuild the whole deck and keep the Outline.

## Left for acceptance

Run 45's checks with one deck per call (with and without an Outline): figures flagged, Internal privacy, one Revision, time to Ready and cost; open each file in PowerPoint, Keynote and Google Slides.
