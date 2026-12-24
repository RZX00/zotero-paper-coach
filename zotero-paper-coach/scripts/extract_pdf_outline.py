#!/usr/bin/env python3
"""Extract per-page text or a document confidence/TOC summary from a PDF."""
from __future__ import annotations

import argparse
import json
import sys

try:
    import pymupdf as fitz  # PyMuPDF 1.24.3+; the old 'fitz' name now warns on import
except ImportError:
    import fitz

COACH_PREFIXES = ('Zotero Paper Coach', 'OpenClaw')


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def parse_pages_spec(spec: str, page_count: int) -> list[int]:
    """Parse a 1-indexed page selection like '1-3,5,8-10' into sorted unique 0-based indices."""
    indices: set[int] = set()
    for part in spec.split(','):
        token = part.strip()
        if not token:
            continue
        if '-' in token:
            pieces = token.split('-', 1)
            if len(pieces) != 2 or not pieces[0].strip().isdigit() or not pieces[1].strip().isdigit():
                raise ValueError(f'Invalid page range: {token!r}')
            start, end = int(pieces[0]), int(pieces[1])
            if start < 1 or end < start or end > page_count:
                raise ValueError(f'Page range {token!r} out of bounds (1-{page_count})')
            indices.update(range(start - 1, end))
        else:
            if not token.isdigit():
                raise ValueError(f'Invalid page number: {token!r}')
            pno = int(token)
            if pno < 1 or pno > page_count:
                raise ValueError(f'Page {pno} out of bounds (1-{page_count})')
            indices.add(pno - 1)
    if not indices:
        raise ValueError(f'Empty page selection: {spec!r}')
    return sorted(indices)


def build_summary(doc: fitz.Document, pdf_path: str, max_chars: int) -> dict:
    total_chars = 0
    total_words = 0
    low_text_pages: list[int] = []
    coach_annots = 0
    other_annots = 0
    pages_info: list[dict] = []

    for i, page in enumerate(doc):
        text = page.get_text('text')
        chars = len(text)
        words = len(text.split())
        images = len(page.get_images())
        total_chars += chars
        total_words += words
        if chars < 120:
            low_text_pages.append(i + 1)
        for annot in (page.annots() or []):
            title = (annot.info or {}).get('title') or ''
            if title.startswith(COACH_PREFIXES):
                coach_annots += 1
            else:
                other_annots += 1
        preview = ' '.join(text.split())[:120]
        pages_info.append({
            'page': i + 1,
            'chars': chars,
            'words': words,
            'images': images,
            'truncated': chars > max_chars,
            'preview': preview,
        })

    toc = [{'level': lvl, 'title': title, 'page': pno} for lvl, title, pno in (doc.get_toc() or [])]
    avg_chars = total_chars / doc.page_count if doc.page_count else 0.0
    likely_scanned = bool(
        doc.page_count > 0 and (
            (len(low_text_pages) / doc.page_count) >= 0.5
            or avg_chars < 150
        )
    )
    return {
        'pdf': pdf_path,
        'page_count': doc.page_count,
        'total_chars': total_chars,
        'total_words': total_words,
        'likely_scanned': likely_scanned,
        'low_text_pages': low_text_pages,
        'toc': toc,
        'existing_annotations': {
            'total': coach_annots + other_annots,
            'coach': coach_annots,
            'other': other_annots,
        },
        'pages': pages_info,
    }


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser(description='Extract per-page text or summary metadata from a PDF.')
    ap.add_argument('pdf')
    ap.add_argument('-o', '--output', help='Write JSON to this file (UTF-8) instead of stdout')
    ap.add_argument('--summary', action='store_true', help='Output document stats, TOC, scan detection, and annotation counts')
    ap.add_argument('--pages', help='1-indexed page subset, e.g. "1-5,8,12-15" (ignored when --summary is set)')
    ap.add_argument('--max-chars', type=int, default=12000, help='Maximum characters kept per page (default 12000)')
    args = ap.parse_args()

    if args.max_chars < 1:
        print('[error] --max-chars must be >= 1', file=sys.stderr)
        return 2

    try:
        doc = fitz.open(args.pdf)
    except Exception as e:
        print(f'[error] cannot open PDF {args.pdf}: {e}', file=sys.stderr)
        return 1

    try:
        if doc.needs_pass:
            print(f'[error] {args.pdf} is password-protected; unlock it before extracting', file=sys.stderr)
            return 1

        if args.summary:
            payload = build_summary(doc, args.pdf, args.max_chars)
        else:
            if args.pages:
                try:
                    selected = parse_pages_spec(args.pages, doc.page_count)
                except ValueError as e:
                    print(f'[error] {e}', file=sys.stderr)
                    return 2
            else:
                selected = list(range(doc.page_count))
            payload = []
            for i in selected:
                text = doc[i].get_text('text')
                payload.append({
                    'page': i + 1,
                    'text': text[:args.max_chars],
                })
    finally:
        doc.close()

    text_out = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        # Writing the file ourselves avoids shell redirection re-encoding the text
        # (Windows PowerShell 5.1 turns `>` output into UTF-16 and mangles CJK).
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(text_out + '\n')
    else:
        print(text_out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
