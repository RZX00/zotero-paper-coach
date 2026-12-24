# Density profiles

Measure density by **highlight anchors** (marked passages), not total annotation objects. One highlight plus one text note is still 1 anchor.

## Target ranges per run

| Profile | Typical anchors / body page | Typical total (10–25 body pages) | What to include |
|---|---:|---:|---|
| `light` | 0.5–0.8 | 6–12 | Backbone only: core claim, 1 key result, 1 limitation, conclusion |
| `medium` (default) | 0.9–1.3 | 10–24 | Backbone + key evidence + unfamiliar term explanations + 1–2 caveats per section |
| `heavy` | 1.3–1.8 | 16–36 | Evidence chain, method anchors, caveats, and detailed term notes |
| `teaching` | 1.8–2.5 | 20–45 | Step-by-step plain-language guidance, reading-order notes, section prompts |

Adjust upward by 15–25% for dense humanities, philosophy, or legal prose; adjust downward for figure-heavy or formula-heavy pages.

## Long documents (>40 pages)

Never try to annotate a 40+ page book or report in one blind pass.

1. Run `extract_pdf_outline.py paper.pdf --summary` (or `annotate_epub.py book.epub --extract`) first to get the table of contents and page/chapter sizes.
2. Annotate chapter by chapter (using `--pages 1-15`, then `16-30`, etc., or targeting specific `chapter` numbers for EPUBs) so notes stay sharp and context does not overflow.

## Anti-patterns

- Never highlight consecutive sentences when one anchor sentence plus a plain-language note covers the paragraph.
- Never space two margin icons on adjacent lines when using `--note-style both` or `icon`.
- Do not annotate references, legal boilerplate, or formula scaffolding unless the user's goal explicitly requires it (add a single `[跳过]` note instead).
- When reporting density, mention body pages, anchor count, and any skipped sections.
