# Zotero workflows, plan schema, and fallbacks

Be honest about what each backend actually writes. Do not claim Zotero-native DB annotations unless an implemented bridge actually created them.

## Backends at a glance

| Format | Default path | What gets written | Notes |
|---|---|---|---|
| **PDF** (standalone or Zotero attachment) | `annotate_pdf.py` | Embedded PDF highlights (comment inside highlight by default via `--note-style highlight`) | Reopen in Zotero to view. If the user clicks **Import Annotations** in Zotero, annotations move into Zotero's DB and `remove_coach_annots.py` can no longer clean them. |
| **EPUB** | `annotate_epub.py` | New `.annotated.epub` with `<aside class="zpc-note" data-zpc="true">` callout boxes under matched paragraphs | Pure stdlib, zero coordinate drift, works in light & dark themes; `--clean` strips every injected note. Original EPUB stays untouched. |
| **HTML / Markdown / public URL** | `ingest_to_pdf.py` → `annotate_pdf.py` | Clean paginated A4 PDF with inline images & bookmarks, then highlights | Optionally uses `defuddle` CLI for URLs; never bypasses logins or CAPTCHAs. |
| **Zotero read-back (all formats)** | `zotero_read.py` | Strictly read-only (copies `zotero.sqlite` + `-wal`/`-shm` to temp dir) | Locates attachments, extracts user/coach highlights across PDF, EPUB, and snapshots; PDF links use `?annotation=<key>` so journal page labels never jump wrong. |

Note on **Zotero 11 Local API**: Zotero 11 exposes `POST /api/local/authorize` and write endpoints on `server_localAPI.js`, disabled by default behind an interactive approval prompt. EPUB CFI positioning is not yet verified, so EPUB inline callout boxes + PDF write-back + Connector import remain the stable zero-config path.

## Importing into Zotero desktop

Never use `open -a Zotero /path/to/file.pdf` on macOS (fails with unsupported format). Use:

```bash
<python> <skill-dir>/scripts/import_pdf_to_zotero.py file.pdf \
  --title "Title" \
  --collection "Reading List" \
  --tags "paper-coach" \
  --json
```

- Supports both `.pdf` (`application/pdf`) and `.epub` (`application/epub+zip`).
- Always bypasses system `HTTP(S)_PROXY` for `127.0.0.1:23119`.
- Auto-detects custom `extensions.zotero.dataDir` from Zotero `prefs.js` (or pass `--data-dir`).
- If upload fails after sending with `"imported": "unknown"`, **check Zotero before retrying** to avoid duplicate imports.
- **WSL note**: WSL2 cannot reach Windows `127.0.0.1:23119` directly; run `import_pdf_to_zotero.py` using Windows Python (e.g. `py.exe`).

## Annotation plan schema (v2 JSON)

Both `annotate_pdf.py` and `annotate_epub.py` accept either a flat JSON list or the full v2 object:

```json
{
  "version": "2.0",
  "backend_mode": "pdf-writeback",
  "user_profile": {
    "goal": "business-finance",
    "style": "mentor",
    "density": "medium",
    "language": "zh-CN"
  },
  "items": [
    {
      "item_id": "a1",
      "page": 1,
      "anchor_text": "exact phrase copied from extracted text",
      "color": "green",
      "note_label": "[词解]",
      "note_content": "Plain everyday explanation.",
      "confidence": "high"
    }
  ]
}
```

For EPUB plans, use `"chapter": 1` (1-indexed spine chapter) instead of `"page"` (or omit `"chapter"` to search across chapters).

## Failure modes & honest fallbacks

- **Missing `pymupdf`**: tell the user and ask before running `<python> -m pip install -U pymupdf`. EPUB annotation and `zotero_read.py` are pure stdlib and still work without it.
- **Scanned PDF / low text (`likely_scanned: true` in `--summary`)**: downgrade to `guide-only` (reading guide + annotation plan); do not promise precise highlighting without explicit user consent.
- **Password-protected or corrupted PDF**: preserve original, report error cleanly, stop.
- **Locked PDF on Windows**: ask the user to close the PDF viewer or Zotero tab, then retry.
- **Multiple Zotero candidates**: list them with `zotero_read.py --locate` and ask before mutating the wrong file.
- **Cleanup ambiguity**: default to `clean-coach-only` (matches `Zotero Paper Coach` and legacy `OpenClaw` prefixes); run `--all` (`wipe-all`) only after explicit confirmation in this conversation.
