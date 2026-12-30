# XLSX Artifacts

Status: done, awaiting acceptance on real calls (45's checks, for sheets)
Layer: L5
Blocked by: 45 (started ahead of it at the Owner's request, 14-Dec-2026)

## What

The requester defines the sheet's **Columns** in the New Artifact dialog: a name, a type (Text, Number, Currency, Percentage, Date, Yes / No, Enum with at least two options) and a description, in order, as many as needed. A Spreadsheet has no Length and no row limit: the sources decide how many rows it holds (every item that fits what a row stands for, nothing extra). The model may write all it can in one answer, and the job has 10 minutes, as a meeting's sheets are small to medium. The Materials are searched for the request and each Column, up to 100 passages. The model's answer schema is built from the columns, one required field per column, so none can be lost, added or shifted; Enum and Yes/No cells are constrained to their options.

The model first says what one row stands for, then for each Column whether the sources fill it or a formula computes it. Formulas are written by column name (`[Price]` same row, `{Price}` whole column), checked against an allow-list of classic functions with no cell addresses, sheets or names, and sent back once with the reasons if they don't check; still broken, the Version fails saying which Column. Totals (sum, average, min, max, count) only where they fit the type.

Values are tidied to their Column (Enum to its option as spelled, Yes/No), and each value filled from the sources is figure-checked: an Unsupported Figure is highlighted in amber with a note and counted on the card.

The workbook: a title block, a frozen, filterable header with each Column's description as a note, typed and formatted values, live formulas, Enum and Yes/No dropdowns, a totals row that follows the filter (SUBTOTAL), and an About sheet (each row, Columns and how each is filled, notes, Sources, the AI note, the Internal warning). Text that starts "=" stays text. Revisions rebuild the whole sheet.

## Supersedes

ADR 0019's "formulas only as sums and averages" (see its Consequences).

## Left for acceptance

Run 45's checks with one spreadsheet per call: figures flagged, Internal privacy, one Revision, time to Ready and cost.
