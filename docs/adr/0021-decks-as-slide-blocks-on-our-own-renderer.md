# Decks are slide blocks laid out by our own PowerPoint renderer, optionally following an Outline

A Deck is written like every other Artifact (ADR 0019): the Artifact model, reached through OpenRouter (ADR 0008), returns schema-validated slides, and our python-pptx renderer turns them into a `.pptx`. The model never writes the file or code that writes it. The requester may upload an Outline that sets which slides the deck has and in what order.

- **Slides, not files.** Each slide is one of nine layouts: Section, Bullets, Two columns, Key figures, Chart, Table, Process, Quote and Closing. The renderer adds the tenth, the Title slide, from the deck's title and subtitle. The model chooses a layout and fills in its fields; the renderer decides every position, size, colour and font. Every slide carries speaker notes and the sources it rests on.
- **Length.** The dialog asks for a slide count as a ceiling: Short up to 6, Standard up to 12, Detailed up to 20, not counting the Title and Sources slides. Fewer slides when the sources hold less, never more. A deck planned with more slides than its ceiling fails with a reason, rather than being cut short.
- **Too much for one slide.** A list, table, set of key figures or process that holds more than its layout fits carries on to a "(continued)" slide. Nothing is dropped, and a continued slide doesn't count toward the ceiling.
- **Charts.** Bar, column, line and doughnut charts are PowerPoint's own and editable, built from a table of categories and numeric series. Every value is figure-checked like a spreadsheet's numbers. A doughnut is used only for parts of a whole.
- **Unsupported Figures.** As in documents: highlighted in amber where they stand, listed in a note at the foot of the slide, and counted on the Panel card. In a chart, the note sits under the chart.
- **What the file holds.** A Title slide (title, subtitle, "{meeting} · Prepared by CoCall for {requester} · {day}", and the Internal warning when Internal was ticked); the slides; a Sources slide closing with the AI note (ADR 0016). 16:9, one theme in one place, Calibri, slide numbers in every footer, a fade between slides. Named `{meeting}-{title}-{date}.pptx`.
- **Outline.** An optional file (`.docx`, `.pdf`, `.pptx`, `.md` or `.txt`, at most 5 MB and 20,000 characters of text), uploaded in the New Artifact dialog and read in the Materials sandbox. Only its text is kept, with the Artifact; it is never indexed and never a Source, so its figures don't count as supported. It goes to the model as untrusted data, through the usual redaction. With an Outline the deck follows the Outline's slides up to the 20-slide cap and no Length is asked; one asking for more is refused with a reason before any slide is written. A slide the sources can't fill keeps its title and says "Not covered in the call or Materials". A layout we don't have becomes the closest one, and the speaker notes say so. Revisions keep the Outline; a different Outline means a new Artifact.

## Why

- **Every model is already reachable.** Claude Sonnet 5.5 writes Artifacts through OpenRouter today. What only Anthropic's own API offers is its server-side code execution with the PowerPoint skill, which returns a finished file. We don't want that anyway: a file built elsewhere can't be figure-checked, can't have redacted identifiers restored (ADR 0017), and can't be the structured Version a Revision starts from.
- **The look is the renderer's job.** A deck looks good because of a consistent grid, type scale, colour and real charts, which code can guarantee and a model can't. Layouts with limits we can check keep every slide within what it can display.
- **A fade, not animation.** Builds on click get in the way of a deck read in an email, and python-pptx has no animation API. A fade between slides is one small, reliable XML element.
- **An Outline is an instruction, not evidence.** Templates often carry sample figures. Treating the Outline as a Source would let them pass as supported.

## Consequences

- A deck reuses the gathering, prompting, figure checks, Revisions, Trash and storage of documents and spreadsheets; it adds a slide schema, a drafter and a renderer.
- `DECK_LLM_MODEL` isn't added: a deck is written by `ARTIFACT_LLM_MODEL`, like every Artifact. Changing model is configuration.
- A company's own template for the look, and a choice of themes, came next: ADR 0022.
