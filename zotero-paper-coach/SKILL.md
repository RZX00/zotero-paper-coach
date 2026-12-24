---
name: zotero-paper-coach
description: Plain-language reading coach for papers, business/finance reports, web articles, and EPUB books inside Zotero. Explains unfamiliar terms and acronyms, marks skippable sections, writes structured PDF highlights or EPUB inline callout notes, converts HTML/Markdown/public URLs to paginated PDFs, and reads back user highlights from Zotero for follow-up coaching. Triggers on 论文标注、读论文、画重点、高亮、边注、精读、文献综述、财报、EPUB、网页转PDF、Zotero.
---

# Zotero Paper Coach

Turn dense papers, business/finance reports, web articles, and EPUB books into readable, plain-language study copies — and read back the user's own highlights from Zotero for follow-up coaching.

All file paths (`references/…`, `scripts/…`) are relative to the directory containing this `SKILL.md`. Resolve them against that directory before reading a file or running a script.

## Choose the right workflow

| Input / Task | Workflow |
|---|---|
| **PDF** (standalone or Zotero attachment) | `extract_pdf_outline.py --summary` → plan → `annotate_pdf.py` |
| **EPUB book** | `annotate_epub.py --extract` → plan → `annotate_epub.py` (writes `.annotated.epub` with inline `<aside>` callouts; original untouched) |
| **Local HTML / Markdown / public URL** | `ingest_to_pdf.py` → `annotate_pdf.py` → optional `import_pdf_to_zotero.py` |
| **Find a paper in Zotero** | `zotero_read.py --locate "<title or key>"` |
| **Coach from the user's own Zotero highlights** | `zotero_read.py --annotations <key> --user-only` → explain confusing passages in plain language |

## Quick start

1. Locate or ingest the source (ask only if multiple Zotero candidates match).
2. Inspect structure and confidence (`extract_pdf_outline.py --summary` for PDFs; `annotate_epub.py --extract` for EPUBs). For documents over **40 pages**, work chapter by chapter (`--pages 1-15`, or per `chapter`).
3. Confirm missing configuration only; default aggressively to:
   - **goal**: `beginner-learning` (also: `quick-read` | `exam-prep` | `literature-review` | `replication` | `citation-harvest` | `business-finance`)
   - **style**: `mentor` (`top-student` | `critical-researcher` | `executive-brief`)
   - **density**: `medium` (`light` | `medium` | `heavy` | `teaching`)
   - **color scheme**: `standard` (`minimal` | `research`)
   - **rewrite mode**: `clean-coach-only` (`append` | `wipe-all`)
   Read `references/goals-and-styles.md` and `references/density.md` when choosing priorities and target counts.
4. Build the v2 annotation plan JSON first (schema in `references/zotero-and-fallbacks.md`).
5. Run `--dry-run --report report.json --strict` before writing.
6. Write highlights/callouts (always backing up before mutating a PDF in place).
7. Optionally write `paper.reading-guide.md` using `references/guide-template.md`, or import into Zotero via `import_pdf_to_zotero.py`.

## Plain-language note rules (mandatory)

Write for someone who **does not understand this document yet**. A note earns its place only when it removes a reading obstacle, explains a term or argument in everyday words, or tells the reader what to read or skip next.

Labels: `[怎么读]` · `[跳过]` · `[词解]` · `[人话]` · `[前提]` · `[核心]` · `[证据]` · `[基准]` · `[限制]` · `[别搞混]`

- **Explain every unfamiliar acronym or jargon term** the first time it appears (how a metric is calculated or a tiny example). Never copy unexplained jargon into a note.
- **Never front-load later chapters' concepts** into page 1's opening note.
- **Never preach or lecture** (no "别急着……", "赶紧……", "顺序搞反会早夭", "最危险的陷阱是……"). State facts, premises, and concrete effects plainly.
- **Never use AI clichés or corporate buzzwords** ("破掉二分法", "核心矛盾", "内部张力", "杀手锏", "免死金牌", "通关勋章", "赋能/抓手/闭环/链路/颗粒度/心智").
- **Never merely paraphrase an obvious sentence** without adding term explanation, cross-page context, or reading guidance.

See `references/goals-and-styles.md` for full Good vs Bad note examples.

## Running the scripts

- `<skill-dir>` is the folder containing this `SKILL.md`.
- `<python>` is `python3` on macOS/Linux and `python` (or `py -3`) on Windows. Quote paths with spaces.
- Required only for PDF scripts: `pymupdf` (`<python> -m pip install -U pymupdf` — ask before installing). Older releases like `1.25.3` can occasionally drop characters in `rawdict` extraction. `annotate_epub.py`, `zotero_read.py`, and `import_pdf_to_zotero.py` are **pure stdlib**.

### PDF workflow (`clean-coach-only`)
1. Summary & scan check: `<python> <skill-dir>/scripts/extract_pdf_outline.py paper.pdf --summary`
2. Extract text (use `-o`, never shell redirection on Windows PS 5.1; use `--pages 1-15` for long PDFs):
   `<python> <skill-dir>/scripts/extract_pdf_outline.py paper.pdf -o outline.json`
3. Remove prior coach annotations (keeps legacy `OpenClaw` cleanup and user annotations):
   `<python> <skill-dir>/scripts/remove_coach_annots.py paper.pdf --backup`
4. Validate & write (accepts flat JSON list OR v2 `{"items": [...]}` directly):
   `<python> <skill-dir>/scripts/annotate_pdf.py paper.pdf plan.json --dry-run --report dryrun.json --strict`
   `<python> <skill-dir>/scripts/annotate_pdf.py paper.pdf plan.json --backup --report write.json --strict`
   - Default `--note-style highlight` stores note text inside each highlight so Zotero's sidebar never duplicates entries. Use `--note-style both` only for PDF viewers that benefit from margin sticky-note icons (or `--note-style icon` for icons only).
   - Matching uses the character-level folded matcher first (font switches, superscripts, cross-column wraps, ligatures, curly quotes, dashes, CJK wraps) with hyphen fidelity protecting negative signs and numeric ranges (e.g. `−0.12`, `r = −.32`, `1–5`).
   - Re-running the same plan is idempotent (`duplicate`). `wipe-all` (`remove_coach_annots.py --all`) deletes user annotations too — only run after explicit confirmation.

### Web / HTML / Markdown → PDF
`<python> <skill-dir>/scripts/ingest_to_pdf.py <source.html|source.md|https://...> -o out.pdf --title "Title" --json`

### EPUB inline-callout workflow
1. Extract chapters: `<python> <skill-dir>/scripts/annotate_epub.py book.epub --extract -o chapters.json`
2. Validate & write (defaults to `book.annotated.epub`, never mutating the original):
   `<python> <skill-dir>/scripts/annotate_epub.py book.epub plan.json --dry-run --strict`
   `<python> <skill-dir>/scripts/annotate_epub.py book.epub plan.json -o book.annotated.epub --json --strict`
3. Strip injected notes cleanly: `<python> <skill-dir>/scripts/annotate_epub.py book.annotated.epub --clean -o clean.epub`

### Zotero import & read-back
- Import PDF or EPUB (bypasses system proxies, auto-detects custom `dataDir` from `prefs.js`; on WSL2 run via Windows Python):
  `<python> <skill-dir>/scripts/import_pdf_to_zotero.py file.pdf --title "Title" --collection "Reading List" --tags "paper-coach" --json`
  If upload fails after sending with `"imported": "unknown"`, check Zotero before retrying.
- Locate or read highlights strictly read-only (never writes `zotero.sqlite`):
  `<python> <skill-dir>/scripts/zotero_read.py --recent 15`
  `<python> <skill-dir>/scripts/zotero_read.py --locate "PMF"`
  `<python> <skill-dir>/scripts/zotero_read.py --annotations <KEY> --user-only --json`

## Safety & honesty

Always back up before mutating a file, preserve user annotations by default, disclose low extraction confidence (`likely_scanned: true`), and never claim Zotero-native DB annotation writes when only PDF write-back or EPUB inline callout boxes were used.

## References

- `references/goals-and-styles.md` — 7 goals (incl. `business-finance`), styles, color semantics, plain-language Good vs Bad examples
- `references/density.md` — density profiles and >40-page chapter-splitting rule
- `references/guide-template.md` — `paper.reading-guide.md` template with Zotero deep links and self-check questions
- `references/zotero-and-fallbacks.md` — backends, Zotero import/WSL notes, v2 plan schema, and failure modes
