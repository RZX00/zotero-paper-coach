---
name: zotero-paper-coach
description: Annotate academic papers and Zotero-managed PDF attachments with structured, high-value highlights and mentor-style notes. Use when a user wants paper pre-highlighting, reading guidance, layered annotation styles, note density control, color-coded importance, Zotero/PDF write-back, or a reusable workflow for studying, literature review, exam prep, or paper comprehension. Also triggers on 论文标注、读论文、画重点、高亮、边注、精读、文献综述、Zotero.
---

# Zotero Paper Coach

Provide paper annotation as a reading-coach workflow, not as raw highlighting.

All file paths in this skill (`references/…`, `scripts/…`, `DESIGN.md`) are relative to the directory that contains this `SKILL.md`. Resolve them against that directory before reading a file or running a script; the skill works the same in any agent that loads Agent Skills (for example Claude Code or Codex).

## Quick start

When invoked, do this in order:

1. Identify the target document and whether the write target is:
   - a Zotero local PDF attachment, or
   - a standalone PDF.
2. Ask for the minimum annotation configuration if the user did not specify it.
3. Produce an internal annotation plan before writing anything.
4. Back up the PDF.
5. Remove only prior annotations created by this skill unless the user explicitly asks to wipe all annotations.
6. Write highlights and notes back to the PDF.
7. Optionally generate a sidecar reading guide markdown file.

## Minimum configuration to collect

Ask only for missing items. Default aggressively when the user is vague.

Collect these knobs:

- **goal**: `beginner-learning` | `quick-read` | `exam-prep` | `literature-review` | `replication` | `citation-harvest` | `business-finance`
- **style**: `mentor` | `top-student` | `critical-researcher` | `executive-brief`
- **density**: `light` | `medium` | `heavy` | `teaching`
- **note depth**: `brief` | `explain` | `teach`
- **color scheme**: `standard` | `minimal` | `research`
- **rewrite mode**: `clean-coach-only` | `append` | `wipe-all`

Recommended defaults:

- goal: `beginner-learning`
- style: `mentor`
- density: `medium`
- note depth: `explain`
- color scheme: `standard`
- rewrite mode: `clean-coach-only`

## Annotation semantics

Use stable color meaning. Do not improvise colors per run.

Read `references/annotation-styles.md` when deciding style, density, and color policy.
Read `references/user-modes.md` when mapping the user's actual job to annotation behavior.

### Standard color scheme

- **Yellow**: core claim, must-read result, takeaway sentence
- **Blue**: evidence, method, metric, experimental setup
- **Pink**: limitation, caveat, failure mode, uncertainty
- **Green**: definition, orientation sentence, beginner-friendly framing
- **Orange**: quotable sentence, reusable summary, literature-review worthy line

## Workflow

### Step 1: Locate the source

For Zotero use cases:

- Prefer local attachment write-back to the Zotero-managed PDF file.
- Confirm the exact paper before editing if multiple candidates exist.
- If direct Zotero UI automation is unavailable, edit the underlying PDF attachment.
- When a generated or modified PDF needs to be inspected inside Zotero desktop, read `references/zotero-import-workflow.md` and prefer the helper script instead of `open -a Zotero file.pdf`.

For standalone PDFs:

- Work directly on the file path the user provided.

### Step 2: Inspect the document

Extract enough text to identify:

- title and abstract
- research question / gap
- contribution or key points
- methods and dataset choices
- central results
- limitations / caveats
- conclusion

When the PDF is scanned or text extraction is poor, say so and switch to a reduced-confidence workflow.
Read `references/backend-modes.md` and `references/failure-and-fallbacks.md` when choosing whether to write back or downgrade.

### Step 3: Build an annotation plan

Do not highlight as you read blindly.

Create an internal plan with:

- target pages
- target sentences or paragraph anchors
- highlight color
- note label
- note content
- rationale for inclusion
- item confidence
- whether the item should be promoted into the reading guide

Read `references/annotation-plan-schema.md` for the recommended plan shape.

The plan should optimize for learning value, not raw coverage.

### Step 4: Map the plan to the user goal

#### beginner-learning
Prioritize:
- research question
- why the paper matters
- main findings
- limitations
- plain-language explanations
- suggested reading order

#### quick-read
Prioritize:
- abstract core lines
- contribution list
- 3 to 8 strongest result sentences
- main caveat
- conclusion

#### exam-prep
Prioritize:
- definitions
- framework and variables
- key findings
- compare/contrast points
- memorable sentences suitable for recall

#### literature-review
Prioritize:
- gap statement
- novelty claim
- strongest evidence sentences
- explicit limitations
- quotable synthesis lines
- relation to prior work

#### replication
Prioritize:
- data sources
- model/config choices
- metrics
- evaluation protocol
- implementation caveats
- anything likely to cause reproduction errors

#### citation-harvest
Prioritize:
- precise claims
- scoped findings
- definitions worth quoting
- limitation statements that prevent overclaiming

#### business-finance
Prioritize:
- plain-language definitions of financial and business metrics (EBITDA, ARR, NRR, gross margin, burn multiple, cash flow, SBC)
- concrete facts separated from PR/boilerplate claims
- risk factors, key assumptions, and unit-economics red flags
- `[跳过]` notes marking legal boilerplate or fictional filler stories

### Step 5: Write plain-language reader-first notes

Write for someone who **does not understand this paper yet**. A note earns its place only when it removes a reading obstacle, explains a term or argument in plain words, or tells the reader what to read/skip next. Avoid empty comments like “important” and avoid book-review commentary.

Use short labels like:

- `[怎么读]` — which sections to read closely, which pages connect together
- `[跳过]` — fictional case studies, promo paragraphs, or repetitive passages safe to skim
- `[词解]` — plain-language definition of an acronym, metric, or jargon term (include how a metric is computed or a tiny example)
- `[人话]` — rewrite a dense sentence into everyday speech
- `[前提]` — scope boundary or condition under which the claim holds (neutral, matter-of-fact)
- `[核心]` / `[主张]` — the plain takeaway of a key paragraph
- `[证据]` / `[方法]` / `[基准]` — what example, experiment, or number backs the claim
- `[限制]` / `[别搞混]` — caveats, counter-examples, or easily confused terms

Hard rules for note quality (see examples in `references/annotation-styles.md`):

- **Never copy unexplained jargon or acronyms** from the paper into a note. The first time an acronym appears (e.g., `ARR`, `NRR`, `CAC`, `burn multiple`, `p-value`, `ablation`), explain it in plain words.
- **Never front-load later concepts** on page 1 before the reader has met them.
- **Never preach or lecture** (avoid “别急着……”, “赶紧……”, “顺序搞反会早夭”, “最危险的陷阱是……”); state facts, premises, and concrete effects plainly.
- **Never use AI summary clichés or corporate buzzwords** (avoid “破掉二分法”, “核心矛盾”, “内部张力”, “杀手锏”, “免死金牌”, “通关勋章”, “赋能/抓手/闭环/链路/颗粒度/心智”).
- **Never merely paraphrase an obvious sentence** without adding term explanation, cross-page context, or reading guidance.

## Density policy

Read `references/density-profiles.md` when choosing how much to mark. Compute density dynamically from body pages, body words, and paragraph density rather than relying on a fixed total count.

Rules:

- `light`: mark only backbone sentences; minimal notes
- `medium`: mark backbone + key evidence + 1-2 limitations per section
- `heavy`: include method anchors, evidence chain, caveats, and reuse lines
- `teaching`: include reading prompts, plain-language notes, and section-level guidance

Avoid the “yellow wallpaper” failure mode. If many adjacent sentences are important, prefer one anchor highlight plus a note explaining the paragraph’s role.

## Output options

Primary output is the annotated PDF.

Optional sidecar outputs:

- `paper.reading-guide.md`
- `paper.annotation-plan.md`
- `paper.annotation-plan.json`

Treat the reading guide as a first-class teaching artifact, not a debug byproduct.

If the user asks for teaching support, generate a reading guide using `references/reading-goals.md`.

## Dependency policy

This skill may rely on local PDF tooling.

Preferred stack:

- Python 3
- `pymupdf` for annotation creation, update, and deletion

Optional helpers when needed:

- OCR/text extraction tooling for scanned PDFs
- SQLite inspection for local Zotero attachment lookup

Before first write on a machine, mention missing required dependencies and ask before installing them. Install with the same interpreter that runs the scripts: `<python> -m pip install -U pymupdf` (a current PyMuPDF release is recommended; older releases such as 1.25.3 can occasionally drop characters in `rawdict` extraction); check with `<python> -c "import fitz"`.
Do not claim Zotero-native support unless it is actually implemented.

## Running the scripts

- `<skill-dir>` is the directory that contains this `SKILL.md`.
- `<python>` is `python3` on macOS and Linux, and `python` (or `py -3`) on Windows, where `python3` is often a Microsoft Store stub that fails.
- Quote paths that contain spaces.

Steps for the default rewrite mode (`clean-coach-only`):

1. Extract page text: `<python> <skill-dir>/scripts/extract_pdf_outline.py paper.pdf -o outline.json`. Use `-o` instead of shell redirection; Windows PowerShell 5.1 re-encodes redirected output and corrupts non-ASCII text.
2. Remove this skill's earlier annotations, backing up first: `<python> <skill-dir>/scripts/remove_coach_annots.py paper.pdf --backup`. This also removes annotations written by versions before 2026-10, whose author name starts with `OpenClaw`.
3. Write highlights and notes: `<python> <skill-dir>/scripts/annotate_pdf.py paper.pdf highlights.json --backup`

Other rewrite modes: `append` skips step 2. `wipe-all` runs step 2 with `--all` instead, which deletes every annotation in the file including the user's own; run it only after the user confirms in this conversation.

Backups: `--backup` copies the original to `paper.pdf.bak-paper-coach` only if that file does not exist yet, so the backup always holds the state before the first run of this skill.

`annotate_pdf.py` accepts either a flat JSON list OR the v2 annotation plan object (`{"items": [...]}` from `references/annotation-plan-schema.md`) directly — mapping `anchor_text` → `phrase` and joining `note_label` + `note_content` → `note` automatically.

```json
[
  {"page": 1, "phrase": "exact sentence copied from the extracted text", "color": "yellow", "note": "[主张] 这是全文要你接受的核心判断。", "limit": 1}
]
```

- Copy `phrase` from the extracted text of that page. Matching uses the character-level folded matcher first (so same-line font switches, footnote superscripts, cross-column wraps, ligatures like `ﬁ`, curly vs straight quotes, dash/minus variants, line-end hyphenation, and wrapped CJK lines all match without truncating the highlight), falling back to PyMuPDF's `search_for` only if needed.
- Use `--dry-run` and `--report report.json` (or `--json`) to validate and inspect match coverage before writing; `--dry-run` never mutates the PDF or creates a backup. Pass `--strict` to exit non-zero when any item is `miss`, `partial`, `invalid_page`, or `invalid_item`.
- Re-running the same plan is idempotent: existing highlights written by `Zotero Paper Coach` with the same bounding box and note are skipped and reported as `duplicate`.
- Coverage below 90% emits `[warn] [partial]`, and multiple matches beyond `limit` emit `[warn] ambiguous`. Phrases that still do not match emit `[warn] no match` and are skipped; retry only the failed items with a shorter phrase.
- `page` counts from 1. An item whose `page` is not in the PDF is reported on stderr as `[warn] page … is not in this PDF` and skipped; the other items are still written.
- `limit` must be an integer ≥ 1 (`0`, negative, or non-integer values are skipped with a warning). With `limit` above 1, each occurrence of the phrase gets its own highlight, including occurrences on neighbouring lines.
- Without `--json`, the script prints the number of annotation objects written. By default (`--note-style highlight`), each item writes **one** highlight carrying the note text directly so Zotero's sidebar does not show every note twice. Use `--note-style both` when viewing in PDF readers (like Preview or Acrobat) that benefit from margin sticky-note icons, or `--note-style icon` for sticky notes only.
- Every annotation is stamped with the author name `Zotero Paper Coach`; that author name is what `remove_coach_annots.py` matches.
- If the PDF is open in a reader that locks it (common on Windows), the scripts stop with a message asking the user to close the file; retry after they do.
- `import_pdf_to_zotero.py` bypasses system HTTP(S) proxies for `127.0.0.1:23119`, emits UTF-8 output safely on Windows, and accepts `--data-dir` for custom Zotero data folders. If upload fails after sending with `"imported": "unknown"`, check Zotero before retrying to avoid duplicate imports.

## Safety and write discipline

Always:

- create a backup before mutation
- preserve user annotations unless explicitly told otherwise
- support dry-run planning when asked
- say when extraction confidence is low
- avoid claiming Zotero-native annotation support if only PDF attachment write-back is available

## Bundled resources

Use these references as needed:

- `DESIGN.md`
- `references/annotation-styles.md`
- `references/density-profiles.md`
- `references/reading-goals.md`
- `references/user-modes.md`
- `references/annotation-plan-schema.md`
- `references/backend-modes.md`
- `references/failure-and-fallbacks.md`
- `references/zotero-import-workflow.md`

Use scripts from:

- `scripts/annotate_pdf.py`
- `scripts/remove_coach_annots.py`
- `scripts/extract_pdf_outline.py`
- `scripts/import_pdf_to_zotero.py`
