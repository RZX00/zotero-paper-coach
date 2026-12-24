#!/usr/bin/env python3
"""Minimal starter for writing structured highlights and notes to a PDF.

Input spec (JSON file):
[
  {
    "page": 1,
    "phrase": "exact text to search",
    "color": "yellow|blue|pink|green|orange",
    "note": "[主张] ...",
    "limit": 1
  }
]

Implementation note:
- Phrase matching first compares NFKC-folded page text (normalizing ligatures,
  curly quotes, dash/minus variants, line-end hyphenation, and CJK line wraps)
  so inline font changes and cross-column wraps stay one highlight. Hyphen
  fidelity prefers exact hyphen matches and refuses to drop numeric signs or
  range hyphens.
- If the folded matcher finds nothing, PyMuPDF's own search is used as a
  fallback and checked for coverage (<90% emits [warn] [partial]).
- Multi-line matches are grouped and written as a single highlight annotation
  where possible, instead of one annotation per line fragment.
"""
import argparse
import difflib
import json
import os
import re
import shutil
import sys
import unicodedata

try:
    import pymupdf as fitz  # PyMuPDF 1.24.3+; the old 'fitz' name now warns on import
except ImportError:
    import fitz

# Author name stamped on every annotation; remove_coach_annots.py uses it to clean up
# only what this skill wrote.
AUTHOR = 'Zotero Paper Coach'

COLORS = {
    'yellow': (1.0, 0.92, 0.23),
    'blue': (0.45, 0.72, 0.98),
    'pink': (0.97, 0.58, 0.76),
    'green': (0.67, 0.90, 0.60),
    'orange': (1.0, 0.75, 0.33),
}


HYPHEN_LINE_END = {'-', '\u00ad', '\u2010', '\u2011'}


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def normalize_phrase(text):
    return ' '.join((text or '').split())


def dehyphenate(text):
    # Extracted text keeps end-of-line hyphenation ('gener-\nalization'), while
    # PyMuPDF's search matches the joined word ('generalization').
    return re.sub(r'([^\W\d])-\s+(\w)', r'\1\2', text)


def fold(text):
    # NFKC turns ligature characters (ﬁ ﬂ ﬀ ﬃ ﬄ) and no-break spaces into plain
    # letters and spaces; normalize dash/minus variants and curly quotes too.
    s = unicodedata.normalize('NFKC', text)
    s = re.sub('[\u00ad\u2010\u2011\u2012\u2013\u2014\u2015\u2212]', '-', s)
    s = re.sub('[\u2018-\u201b]', "'", s)
    s = re.sub('[\u201c-\u201f]', '"', s)
    return s


def _is_cjk(ch):
    code = ord(ch)
    return (
        0x3000 <= code <= 0x30FF
        or 0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xAC00 <= code <= 0xD7AF
        or 0xF900 <= code <= 0xFAFF
        or 0xFF00 <= code <= 0xFFEF
    )


def page_lines(page):
    """Text lines of the page as lists of (char, rect), in reading order."""
    lines = []
    for block in page.get_text('rawdict')['blocks']:
        if block['type'] != 0:
            continue
        for line in block['lines']:
            chars = [(c['c'], fitz.Rect(c['bbox'])) for span in line['spans'] for c in span['chars']]
            if chars:
                lines.append(chars)
    return lines


def folded_stream(lines):
    """Fold the page text into one string, remembering which glyph each character came from.

    A hyphen that ends a line and sits between two alphanumerics is dropped, like
    PyMuPDF's own dehyphenation, so 'prompt-' + 'based' reads 'promptbased'.
    owner[i] is the (line, char) index of the glyph behind text[i], or None for the
    space inserted between lines.
    """
    text, owner = [], []
    for n, chars in enumerate(lines):
        last = max((i for i, (c, _) in enumerate(chars) if c.strip()), default=-1)
        following = next((c for c, _ in lines[n + 1] if c.strip()), '') if n + 1 < len(lines) else ''
        joins = (last > 0 and chars[last][0] in HYPHEN_LINE_END and chars[last - 1][0].isalnum()
                 and following.isalnum())
        for i, (c, _) in enumerate(chars):
            if joins and i >= last:
                break
            for ch in fold(c):
                text.append(ch)
                owner.append((n, i))
        if not joins:
            text.append(' ')
            owner.append(None)
    return ''.join(text), owner


def phrase_regex(phrase):
    """Regex for a phrase against the folded page text: hyphens are optional (with
    optional trailing space for line-end hyphenation), and whitespace around CJK
    characters is optional so wrapped Chinese sentences still match."""
    norm = ' '.join(fold(phrase).split())
    parts, after_hyphen = [], False
    for idx, ch in enumerate(norm):
        prev_ch = norm[idx - 1] if idx > 0 else ''
        next_ch = norm[idx + 1] if idx + 1 < len(norm) else ''
        if ch == ' ':
            if after_hyphen or (prev_ch and _is_cjk(prev_ch)) or (next_ch and _is_cjk(next_ch)):
                parts.append(r'\s*')
            else:
                parts.append(r'\s+')
        else:
            if prev_ch and prev_ch not in (' ', '-') and (_is_cjk(prev_ch) or _is_cjk(ch)):
                parts.append(r'\s*')
            if ch == '-':
                parts.append('(-?)')
            else:
                parts.append(re.escape(ch))
        after_hyphen = ch == '-'
    return ''.join(parts)


def _hyphen_fidelity(m, text, owner):
    """Score how faithfully a folded match preserved hyphens/signs in the phrase.

    2 = every hyphen matched or was dropped only at a line break
    1 = a non-numeric hyphen was omitted (e.g. 'pre-training' vs 'pretraining')
    0 = a numeric sign or range hyphen was lost (e.g. '-0.12' vs '0.12', '1-5' vs '15')
    """
    level = 2
    for k in range(1, (m.re.groups or 0) + 1):
        if m.group(k):
            continue
        p = m.start(k)
        a = owner[p - 1] if p > m.start() else None
        b = owner[p] if p < m.end() else None
        if a and b and a[0] != b[0]:  # dropped at a line end
            continue
        before = text[p - 1] if p > m.start() else ' '
        after = text[p] if p < m.end() else ' '
        if not (before.isalpha() or (before.isdigit() and after.isalpha())):
            return 0
        level = 1
    return level


def find_folded_matches(page, phrase):
    """Occurrences of phrase in the page text ignoring ligatures and line-end hyphenation.

    Returns the same shape as group_wrapped_hits: one list of rects per occurrence,
    one rect per line it spans.
    """
    pattern = phrase_regex(phrase)
    if not pattern:
        return []
    lines = page_lines(page)
    text, owner = folded_stream(lines)
    found = [(_hyphen_fidelity(m, text, owner), m) for m in re.finditer(pattern, text, re.IGNORECASE)]
    best = max((lv for lv, m in found if m.group()), default=0)
    groups = []
    for m in [m for lv, m in found if lv == best and lv > 0]:
        glyphs = [owner[i] for i in range(m.start(), m.end()) if owner[i]]
        if not glyphs:
            continue
        (first_line, first_char), (last_line, last_char) = glyphs[0], glyphs[-1]
        rects = []
        for n in range(first_line, last_line + 1):
            start = first_char if n == first_line else 0
            end = last_char if n == last_line else len(lines[n]) - 1
            boxes = [r for c, r in lines[n][start:end + 1] if c.strip()]
            if boxes:
                rects.append(union_rect(boxes))
        groups.append(rects)
    return groups


def rect_of(hit):
    return hit.rect if hasattr(hit, 'rect') else hit


def union_rect(hits):
    rects = [rect_of(hit) for hit in hits]
    out = fitz.Rect(rects[0])
    for rect in rects[1:]:
        out.include_rect(rect)
    return out


def coverage_ratio(page, group, phrase):
    """Compare text under the highlight rects against the target phrase."""
    got_raw = ' '.join(page.get_textbox(rect_of(g)) for g in group).strip()
    want = re.sub(r'[\s\-]+', '', fold(phrase).lower())
    got = re.sub(r'[\s\-]+', '', fold(got_raw).lower())
    if not want or want in got:
        return 1.0, got_raw
    matched = sum(
        block.size
        for block in difflib.SequenceMatcher(None, want, got, autojunk=False).get_matching_blocks()
    )
    return matched / len(want), got_raw


def is_whole_phrase(page, hit, phrase):
    """True when one search hit already covers the whole phrase, so it is an
    occurrence of its own and not a line fragment of a wrapped match."""
    want = ''.join(fold(phrase).split()).lower()
    got = ''.join(fold(page.get_textbox(rect_of(hit))).split()).lower()
    return bool(want) and want in got


def is_whole_group(page, hits_group, phrase):
    """True when the accumulated rects in hits_group already cover the whole phrase."""
    want = ''.join(fold(phrase).split()).lower()
    got = ''.join(fold(' '.join(page.get_textbox(rect_of(h)) for h in hits_group)).split()).lower()
    return bool(want) and want in got


def group_wrapped_hits(hits, page=None, phrase=''):
    """Group consecutive search hits that belong to one wrapped multi-line match.

    PyMuPDF returns one rect/quad per line fragment for wrapped matches. We merge
    nearby vertical fragments into a single logical occurrence so one highlight
    can span multiple lines. Once a group already holds the whole phrase (or a hit
    already holds the whole phrase on its own), it is never merged with its neighbour.
    """
    if not hits:
        return []

    def whole(hit):
        return page is not None and is_whole_phrase(page, hit, phrase)

    groups = [[hits[0]]]
    prev_rect = rect_of(hits[0])
    for hit in hits[1:]:
        rect = rect_of(hit)
        this_whole = whole(hit)
        group_complete = page is not None and is_whole_group(page, groups[-1], phrase)
        prev_h = max(prev_rect.height, 1)
        curr_h = max(rect.height, 1)
        same_line = abs(rect.y0 - prev_rect.y0) <= max(prev_h, curr_h) * 0.25
        vertical_gap = rect.y0 - prev_rect.y1
        # Search rects span the font's full ascent and descent, so on tightly set text the
        # next line's rect starts a little above the previous one's bottom edge.
        wrapped_next_line = (not same_line) and -0.5 * max(prev_h, curr_h) <= vertical_gap <= max(prev_h, curr_h) * 1.5
        same_line_next = (
            same_line
            and -0.25 * max(prev_h, curr_h) <= (rect.x0 - prev_rect.x1) <= max(prev_h, curr_h) * 3.0
        )

        if (wrapped_next_line or same_line_next) and not group_complete and not this_whole:
            groups[-1].append(hit)
        else:
            groups.append([hit])
        prev_rect = rect
    return groups


def save(doc, path):
    try:
        doc.save(path, incremental=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    except Exception:
        tmp = path + '.tmp.pdf'
        try:
            doc.save(tmp)
        except Exception as e:
            try:
                doc.close()
            except Exception:
                pass
            if os.path.exists(tmp):
                os.remove(tmp)
            sys.exit(f'[error] failed to save {path}: {e}')
        doc.close()
        try:
            os.replace(tmp, path)
        except PermissionError:
            # Windows readers often lock the open PDF; leave the original untouched.
            if os.path.exists(tmp):
                os.remove(tmp)
            sys.exit(f'[error] {path} is locked by another program. Close it in your PDF reader or Zotero, then run again.')
        except Exception as e:
            if os.path.exists(tmp):
                os.remove(tmp)
            sys.exit(f'[error] failed to replace {path}: {e}')
        return False
    return True


def load_plan(plan_path):
    """Load either a flat JSON list or a v2 annotation plan object with an 'items' list."""
    # utf-8-sig: PowerShell 5.1 writes a BOM with -Encoding utf8
    try:
        with open(plan_path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        sys.exit(f'[error] cannot read plan file {plan_path}: {e}')

    if isinstance(data, dict) and isinstance(data.get('items'), list):
        items = data['items']
    elif isinstance(data, list):
        items = data
    else:
        sys.exit(
            '[error] the plan file must be a JSON list of {"page", "phrase", ...} objects '
            'or a v2 plan object with an "items" list'
        )

    if not all(isinstance(item, dict) for item in items):
        sys.exit('[error] every entry in the plan must be a JSON object')
    return items


def _annot_bounds(annot):
    verts = annot.vertices
    if verts and len(verts) >= 4:
        quads = [fitz.Quad(verts[i:i + 4]).rect for i in range(0, len(verts) - (len(verts) % 4), 4)]
        if quads:
            return union_rect(quads)
    return annot.rect


def _rects_match(r1, r2, tol=2.0):
    return (
        abs(r1.x0 - r2.x0) <= tol
        and abs(r1.y0 - r2.y0) <= tol
        and abs(r1.x1 - r2.x1) <= tol
        and abs(r1.y1 - r2.y1) <= tol
    )


def _existing_coach_annots(page, note_style):
    existing = []
    annots = page.annots()
    if not annots:
        return existing
    target_type = fitz.PDF_ANNOT_TEXT if note_style == 'icon' else fitz.PDF_ANNOT_HIGHLIGHT
    for a in annots:
        if a.type[0] != target_type:
            continue
        info = a.info or {}
        if info.get('title') == AUTHOR:
            rect = a.rect if note_style == 'icon' else _annot_bounds(a)
            existing.append((rect, (info.get('content') or '').strip()))
    return existing


def _is_duplicate_annot(seen, rect, note_text, tol=2.0):
    norm_note = (note_text or '').strip()
    for prev_rect, prev_note in seen:
        if prev_note == norm_note and _rects_match(prev_rect, rect, tol=tol):
            return True
    return False


def _extract_note(item):
    if 'note' in item and item.get('note') is not None:
        return str(item['note'])
    parts = [
        item[k].strip()
        for k in ('note_label', 'note_content')
        if isinstance(item.get(k), str) and item.get(k).strip()
    ]
    return ' '.join(parts)


def main():
    _configure_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('plan_json')
    ap.add_argument('--backup', action='store_true')
    ap.add_argument('--dry-run', action='store_true', help='Validate and match without modifying the PDF or creating a backup')
    ap.add_argument('--report', help='Write a structured UTF-8 JSON report to this path')
    ap.add_argument('--json', action='store_true', help='Print the structured JSON report to stdout instead of the integer count')
    ap.add_argument('--strict', action='store_true', help='Exit with code 1 if any item is missed, partial, or invalid')
    ap.add_argument(
        '--note-style',
        choices=('highlight', 'icon', 'both'),
        default='highlight',
        help='Where to store note text: highlight (default, avoids duplicate entries in Zotero sidebar), '
             'icon (sticky note icon only), or both (highlight + margin sticky note icon)',
    )
    args = ap.parse_args()

    if args.report:
        report_dir = os.path.dirname(os.path.abspath(args.report))
        if report_dir and not os.path.isdir(report_dir):
            sys.exit(f'[error] report directory does not exist: {report_dir}')

    plan = load_plan(args.plan_json)

    try:
        doc = fitz.open(args.pdf)
    except Exception as e:
        sys.exit(f'[error] cannot open PDF {args.pdf}: {e}')

    if doc.needs_pass:
        doc.close()
        sys.exit(f'[error] {args.pdf} is password-protected; unlock it before annotating')

    if args.backup and not args.dry_run:
        # Shared with remove_coach_annots.py: only the first run creates it, so it
        # always holds the PDF as it was before this skill touched it.
        bak = args.pdf + '.bak-paper-coach'
        if not os.path.exists(bak):
            shutil.copy2(args.pdf, bak)

    report = {
        'pdf': args.pdf,
        'dry_run': args.dry_run,
        'note_style': args.note_style,
        'total_items': len(plan),
        'matched': 0,
        'partial': 0,
        'ambiguous': 0,
        'duplicate': 0,
        'missed': 0,
        'skipped': 0,
        'written_annotations': 0,
        'items': [],
    }
    seen_by_page = {}
    added = 0

    for idx, item in enumerate(plan, 1):
        item_id = item.get('item_id')
        raw_phrase_val = item.get('phrase') if 'phrase' in item else item.get('anchor_text')
        phrase_preview = raw_phrase_val if isinstance(raw_phrase_val, str) else ''
        page_no = item.get('page')

        # bool is an int in Python; a negative or zero index would silently pick a page from the end.
        if isinstance(page_no, bool) or not isinstance(page_no, int) or not 1 <= page_no <= doc.page_count:
            print(f"[warn] page {page_no!r} is not in this PDF (1-{doc.page_count}); skipped phrase: {phrase_preview[:80]!r}",
                  file=sys.stderr)
            report['skipped'] += 1
            report['items'].append({
                'index': idx,
                'item_id': item_id,
                'page': page_no,
                'phrase': phrase_preview,
                'status': 'invalid_page',
                'match_count': 0,
                'written': 0,
                'would_write': 0,
                'coverage': 0.0,
                'matched_text': '',
                'matcher': None,
            })
            continue

        if not isinstance(raw_phrase_val, str) or not normalize_phrase(raw_phrase_val):
            print(f"[warn] invalid phrase on item {idx} (page {page_no}); skipped", file=sys.stderr)
            report['skipped'] += 1
            report['items'].append({
                'index': idx,
                'item_id': item_id,
                'page': page_no,
                'phrase': phrase_preview,
                'status': 'invalid_item',
                'match_count': 0,
                'written': 0,
                'would_write': 0,
                'coverage': 0.0,
                'matched_text': '',
                'matcher': None,
            })
            continue

        raw_limit = item.get('limit', 1)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1:
            print(
                f"[warn] invalid limit {raw_limit!r} on item {idx} (page {page_no}); skipped phrase: {raw_phrase_val[:80]!r}",
                file=sys.stderr,
            )
            report['skipped'] += 1
            report['items'].append({
                'index': idx,
                'item_id': item_id,
                'page': page_no,
                'phrase': raw_phrase_val,
                'status': 'invalid_item',
                'match_count': 0,
                'written': 0,
                'would_write': 0,
                'coverage': 0.0,
                'matched_text': '',
                'matcher': None,
            })
            continue

        raw_color = item.get('color', 'yellow')
        if not isinstance(raw_color, str) or raw_color not in COLORS:
            print(f"[warn] unknown color {raw_color!r} on item {idx} (page {page_no}); using 'yellow'", file=sys.stderr)
            color = COLORS['yellow']
        else:
            color = COLORS[raw_color]

        page = doc[page_no - 1]
        phrase = normalize_phrase(raw_phrase_val)
        note = _extract_note(item)
        limit = raw_limit

        if args.note_style == 'icon' and not note:
            print(f"[warn] icon note-style requires a non-empty note on item {idx} (page {page_no}); skipped", file=sys.stderr)
            report['skipped'] += 1
            report['items'].append({
                'index': idx,
                'item_id': item_id,
                'page': page_no,
                'phrase': raw_phrase_val,
                'status': 'invalid_item',
                'match_count': 0,
                'written': 0,
                'would_write': 0,
                'coverage': 0.0,
                'matched_text': '',
                'matcher': None,
            })
            continue

        groups = find_folded_matches(page, phrase)
        matcher = 'folded' if groups else None
        if not groups:
            hits = page.search_for(phrase, quads=True)
            groups = group_wrapped_hits(hits, page, phrase)
            if groups:
                matcher = 'search_for'
        if not groups and raw_phrase_val != phrase:
            hits = page.search_for(raw_phrase_val, quads=True)
            groups = group_wrapped_hits(hits, page, phrase)
            if groups:
                matcher = 'search_for'
        if not groups and dehyphenate(phrase) != phrase:
            hits = page.search_for(dehyphenate(phrase), quads=True)
            groups = group_wrapped_hits(hits, page, dehyphenate(phrase))
            if groups:
                matcher = 'search_for'
        if not groups:
            print(f"[warn] no match on page {page_no} for phrase: {raw_phrase_val[:80]!r}", file=sys.stderr)
            report['missed'] += 1
            report['items'].append({
                'index': idx,
                'item_id': item_id,
                'page': page_no,
                'phrase': raw_phrase_val,
                'status': 'miss',
                'match_count': 0,
                'written': 0,
                'would_write': 0,
                'coverage': 0.0,
                'matched_text': '',
                'matcher': None,
            })
            continue

        if page_no not in seen_by_page:
            seen_by_page[page_no] = _existing_coach_annots(page, args.note_style)
        seen = seen_by_page[page_no]

        selected = groups[:limit]
        if len(groups) > limit:
            print(
                f"[warn] ambiguous: {len(groups)} occurrences on page {page_no} (using first {limit}) "
                f"for phrase: {raw_phrase_val[:80]!r}",
                file=sys.stderr,
            )

        item_written = 0
        item_would_write = 0
        dup_count = 0
        min_cov = 1.0
        first_text = ''
        for group in selected:
            if matcher == 'folded':
                got_text = ' '.join(page.get_textbox(rect_of(g)) for g in group).strip()
                cov = 1.0
            else:
                cov, got_text = coverage_ratio(page, group, phrase)
            if not first_text:
                first_text = got_text
            if cov < min_cov:
                min_cov = cov
            if cov < 0.90:
                print(
                    f"[warn] [partial] page {page_no} coverage {cov:.0%} for phrase: {raw_phrase_val[:80]!r}",
                    file=sys.stderr,
                )

            anchor = union_rect(group)
            icon_pt = (anchor.x1 + 8, anchor.y0)
            dup_key_rect = fitz.Rect(icon_pt[0], icon_pt[1], icon_pt[0], icon_pt[1]) if args.note_style == 'icon' else anchor
            dup_tol = 4.0 if args.note_style == 'icon' else 2.0
            if args.note_style == 'icon':
                dup = any(
                    prev_note == note.strip()
                    and abs(prev_rect.x0 - icon_pt[0]) <= dup_tol
                    and abs(prev_rect.y0 - icon_pt[1]) <= dup_tol
                    for prev_rect, prev_note in seen
                )
            else:
                dup = _is_duplicate_annot(seen, dup_key_rect, note, tol=dup_tol)
            if dup:
                dup_count += 1
                continue

            seen.append((dup_key_rect, note.strip()))
            if args.note_style == 'highlight':
                item_would_write += 1
            elif args.note_style == 'icon':
                item_would_write += 1 if note else 0
            else:
                item_would_write += 2 if note else 1
            if args.dry_run:
                continue

            if args.note_style in ('highlight', 'both'):
                annot_target = group[0] if len(group) == 1 else group
                a = page.add_highlight_annot(annot_target)
                a.set_colors(stroke=color)
                a.set_info(title=AUTHOR, content=note)
                a.update()
                added += 1
                item_written += 1
            if args.note_style in ('icon', 'both') and note:
                t = page.add_text_annot(icon_pt, note)
                t.set_info(title=AUTHOR, content=note)
                t.update()
                added += 1
                item_written += 1

        if dup_count == len(selected):
            status = 'duplicate'
            report['duplicate'] += 1
        elif min_cov < 0.90:
            status = 'partial'
            report['partial'] += 1
        elif len(groups) > limit:
            status = 'ambiguous'
            report['ambiguous'] += 1
        else:
            status = 'matched'
            report['matched'] += 1

        report['items'].append({
            'index': idx,
            'item_id': item_id,
            'page': page_no,
            'phrase': raw_phrase_val,
            'status': status,
            'match_count': len(groups),
            'written': item_written,
            'would_write': item_would_write,
            'coverage': round(min_cov, 4),
            'matched_text': first_text,
            'matcher': matcher,
        })

    report['written_annotations'] = added
    if not args.dry_run and added > 0:
        save(doc, args.pdf)
    try:
        doc.close()
    except Exception:
        pass

    if args.report:
        with open(args.report, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write('\n')

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(added)

    if args.strict and any(
        it['status'] in {'miss', 'partial', 'invalid_page', 'invalid_item'} for it in report['items']
    ):
        sys.exit(1)


if __name__ == '__main__':
    main()
