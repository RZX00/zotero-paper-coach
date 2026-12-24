#!/usr/bin/env python3
"""Extract chapters from an EPUB and insert/clean plain-language inline coach notes (stdlib only).

Why inline callout boxes?
- Zero third-party dependencies, 100% deterministic placement, works in Zotero 11's
  EPUB reader as well as any other EPUB viewer (light and dark themes).
- Never modifies the original EPUB unless -o points at the same file (with --backup).
- Stores notes as <aside class="zpc-note zpc-color-..." data-zpc="true"> so --clean
  can remove every injected note and stylesheet cleanly.
"""
from __future__ import annotations

import argparse
import html as html_lib
import html.entities
import json
import os
import pathlib
import posixpath
import re
import shutil
import sys
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

XHTML_NS = 'http://www.w3.org/1999/xhtml'
EPUB_NS = 'http://www.idpf.org/2007/ops'
ET.register_namespace('', XHTML_NS)
ET.register_namespace('epub', EPUB_NS)

COLOR_HEX = {
    'yellow': '#eab308',
    'blue': '#3b82f6',
    'pink': '#ec4899',
    'green': '#22c55e',
    'orange': '#f97316',
}

BLOCK_TAGS = {'p', 'li', 'blockquote', 'h1', 'h2', 'h3', 'h4', 'div', 'td', 'dd', 'dt', 'pre', 'figcaption'}
INLINE_APPEND_TAGS = {'li', 'td', 'dd', 'dt'}
EXTRACT_TAGS = {'h1', 'h2', 'h3', 'h4', 'p', 'li', 'blockquote', 'div', 'td', 'dt', 'dd', 'pre', 'figcaption'}
XML_SAFE_ENTITIES = {'amp', 'lt', 'gt', 'quot', 'apos'}

ZPC_CSS = """
aside.zpc-note {
  margin: 0.45em 0 0.9em 0;
  padding: 0.45em 0.75em;
  border-left: 3px solid #22c55e;
  background-color: rgba(128, 128, 128, 0.10);
  border-radius: 3px;
  font-size: 0.92em;
  line-height: 1.5;
  font-style: normal;
}
aside.zpc-note p { margin: 0; }
aside.zpc-color-yellow { border-left-color: #eab308; }
aside.zpc-color-blue { border-left-color: #3b82f6; }
aside.zpc-color-pink { border-left-color: #ec4899; }
aside.zpc-color-green { border-left-color: #22c55e; }
aside.zpc-color-orange { border-left-color: #f97316; }
"""


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def _local_tag(tag: str) -> str:
    return tag.rsplit('}', 1)[-1].lower() if isinstance(tag, str) else ''


def _ns_tag(tag_name: str, root_tag: str) -> str:
    if root_tag.startswith('{'):
        ns = root_tag.split('}', 1)[0][1:]
        return f'{{{ns}}}{tag_name}'
    return tag_name


def _fold(text: str) -> str:
    s = unicodedata.normalize('NFKC', text or '')
    s = re.sub('[\u00ad\u2010\u2011\u2012\u2013\u2014\u2015\u2212]', '-', s)
    s = re.sub('[\u2018-\u201b]', "'", s)
    s = re.sub('[\u201c-\u201f]', '"', s)
    return s


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x3000 <= code <= 0x30FF
        or 0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xAC00 <= code <= 0xD7AF
        or 0xF900 <= code <= 0xFAFF
        or 0xFF00 <= code <= 0xFFEF
    )


def _phrase_pattern(phrase: str) -> re.Pattern[str] | None:
    norm = ' '.join(_fold(phrase).split())
    if not norm:
        return None
    parts: list[str] = []
    after_hyphen = False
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
            parts.append('-?' if ch == '-' else re.escape(ch))
        after_hyphen = ch == '-'
    return re.compile(''.join(parts), re.IGNORECASE)


def _replace_html_entities(xml_text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        if name in XML_SAFE_ENTITIES:
            return m.group(0)
        resolved = html.entities.html5.get(name + ';')
        if resolved is None:
            return m.group(0)
        return ''.join(f'&#{ord(c)};' for c in resolved)
    return re.sub(r'&([A-Za-z][A-Za-z0-9]+);', repl, xml_text)


def _detect_xml_encoding(raw_bytes: bytes) -> str:
    if raw_bytes.startswith(b'\xef\xbb\xbf'):
        return 'utf-8-sig'
    if raw_bytes.startswith((b'\xff\xfe', b'\xfe\xff')):
        return 'utf-16'
    head = raw_bytes[:200].decode('ascii', errors='ignore')
    m = re.search(r'<\?xml[^>]*encoding=["\']([^"\']+)["\']', head, re.I)
    if m:
        return m.group(1).strip()
    return 'utf-8'


def _parse_xhtml(raw_bytes: bytes) -> ET.Element:
    enc = _detect_xml_encoding(raw_bytes)
    text = raw_bytes.decode(enc)
    # Strip DOCTYPE if present (often points to remote XHTML DTDs or causes entity warnings).
    text = re.sub(r'<!DOCTYPE[^>]*>', '', text, flags=re.I)
    text = _replace_html_entities(text)
    return ET.fromstring(text)


def _serialize_xhtml(root: ET.Element) -> bytes:
    body = ET.tostring(root, encoding='unicode', method='xml')
    return ('<?xml version="1.0" encoding="utf-8"?>\n' + body).encode('utf-8')


def _get_spine_chapters(zf: zipfile.ZipFile) -> list[dict]:
    container_root = ET.fromstring(zf.read('META-INF/container.xml'))
    opf_path = None
    for elem in container_root.iter():
        if _local_tag(elem.tag) == 'rootfile' and elem.attrib.get('full-path'):
            opf_path = elem.attrib['full-path']
            break
    if not opf_path:
        raise ValueError('META-INF/container.xml does not specify an OPF rootfile')

    opf_dir = posixpath.dirname(opf_path)
    opf_root = ET.fromstring(zf.read(opf_path))
    manifest: dict[str, tuple[str, str]] = {}
    spine_ids: list[str] = []
    for elem in opf_root.iter():
        ltag = _local_tag(elem.tag)
        if ltag == 'item' and 'id' in elem.attrib and 'href' in elem.attrib:
            manifest[elem.attrib['id']] = (
                elem.attrib['href'],
                elem.attrib.get('media-type', ''),
            )
        elif ltag == 'itemref' and 'idref' in elem.attrib:
            spine_ids.append(elem.attrib['idref'])

    names = set(zf.namelist())
    chapters: list[dict] = []
    idx = 0
    for idref in spine_ids:
        entry = manifest.get(idref)
        if not entry:
            continue
        href, media_type = entry
        decoded_href = urllib.parse.unquote(href.split('#', 1)[0])
        full_href = posixpath.normpath(posixpath.join(opf_dir, decoded_href)) if opf_dir else decoded_href
        if full_href not in names:
            continue
        if media_type and not any(t in media_type.lower() for t in ('xhtml', 'html', 'xml')):
            continue
        if not media_type and not full_href.lower().endswith(('.xhtml', '.html', '.htm', '.xml')):
            continue
        idx += 1
        chapters.append({'chapter': idx, 'href': full_href, 'idref': idref})
    return chapters


def _element_text(elem: ET.Element, ignore_zpc: bool = True) -> str:
    if ignore_zpc and elem.attrib.get('data-zpc') == 'true':
        return ''
    parts: list[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        if ignore_zpc and child.attrib.get('data-zpc') == 'true':
            if child.tail:
                parts.append(child.tail)
            continue
        parts.append(_element_text(child, ignore_zpc=ignore_zpc))
        if child.tail:
            parts.append(child.tail)
    return ''.join(parts)


def _has_extract_descendant(elem: ET.Element) -> bool:
    for child in elem:
        if child.attrib.get('data-zpc') == 'true':
            continue
        if _local_tag(child.tag) in EXTRACT_TAGS or _has_extract_descendant(child):
            return True
    return False


def _direct_nonblock_text(elem: ET.Element) -> str:
    parts: list[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        if child.attrib.get('data-zpc') == 'true':
            if child.tail:
                parts.append(child.tail)
            continue
        if _local_tag(child.tag) not in EXTRACT_TAGS and not _has_extract_descendant(child):
            parts.append(_element_text(child))
        if child.tail:
            parts.append(child.tail)
    return ' '.join(''.join(parts).split())


def _chapter_title_and_text(root: ET.Element, fallback: str) -> tuple[str, str]:
    body = None
    for el in root.iter():
        if _local_tag(el.tag) == 'body':
            body = el
            break
    text_source = body if body is not None else root
    title = ''
    for el in text_source.iter():
        if _local_tag(el.tag) in ('h1', 'h2'):
            t = ' '.join(_element_text(el).split())
            if t:
                title = t
                break
    if not title:
        for el in root.iter():
            if _local_tag(el.tag) == 'title':
                t = ' '.join(_element_text(el).split())
                if t:
                    title = t
                    break

    blocks: list[str] = []

    def collect(parent: ET.Element) -> None:
        for child in parent:
            if child.attrib.get('data-zpc') == 'true':
                continue
            if _local_tag(child.tag) in EXTRACT_TAGS:
                if _has_extract_descendant(child):
                    lead = _direct_nonblock_text(child)
                    if lead:
                        blocks.append(lead)
                    collect(child)
                else:
                    txt = ' '.join(_element_text(child).split())
                    if txt:
                        blocks.append(txt)
            else:
                collect(child)

    collect(text_source)
    if not blocks:
        raw = ' '.join(_element_text(text_source).split())
        if raw:
            blocks.append(raw)
    return title or fallback, '\n\n'.join(blocks)


def _load_plan(plan_path: pathlib.Path) -> list[dict]:
    data = json.loads(plan_path.read_text(encoding='utf-8-sig'))
    if isinstance(data, dict) and isinstance(data.get('items'), list):
        items = data['items']
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError('Plan file must be a JSON list or a v2 plan object with an "items" list')
    if not all(isinstance(it, dict) for it in items):
        raise ValueError('Every entry in the plan must be a JSON object')
    return items


def _extract_label_and_body(item: dict) -> tuple[str, str, str]:
    label = item.get('note_label') if isinstance(item.get('note_label'), str) else ''
    content = item.get('note_content') if isinstance(item.get('note_content'), str) else ''
    if not label and not content and isinstance(item.get('note'), str):
        note_str = item['note'].strip()
        m = re.match(r'^(\[[^\]]+\])\s*(.*)$', note_str, re.S)
        if m:
            label, content = m.group(1), m.group(2)
        else:
            content = note_str
    full = f'{label} {content}'.strip() if label else content.strip()
    return label.strip(), content.strip(), full


def _strip_zpc_detailed(root: ET.Element) -> tuple[int, bool]:
    """Remove all data-zpc="true" nodes, returning (note_count, any_removed)."""
    removed_notes = 0
    changed = False
    for parent in list(root.iter()):
        for child in list(parent):
            if child.attrib.get('data-zpc') == 'true':
                parent.remove(child)
                changed = True
                if _local_tag(child.tag) != 'style':
                    removed_notes += 1
    return removed_notes, changed


def _strip_zpc(root: ET.Element) -> int:
    removed_notes, _ = _strip_zpc_detailed(root)
    return removed_notes


def _ensure_style(root: ET.Element) -> None:
    head = None
    for child in root:
        if _local_tag(child.tag) == 'head':
            head = child
            break
    if head is None:
        head = ET.Element(_ns_tag('head', root.tag))
        root.insert(0, head)
    for child in head:
        if _local_tag(child.tag) == 'style' and child.attrib.get('data-zpc') == 'true':
            return
    style_el = ET.SubElement(head, _ns_tag('style', root.tag), {'type': 'text/css', 'data-zpc': 'true'})
    style_el.text = ZPC_CSS


def _make_aside(root_tag: str, color: str, label: str, body: str) -> ET.Element:
    color_key = color if color in COLOR_HEX else 'green'
    aside = ET.Element(
        _ns_tag('aside', root_tag),
        {'class': f'zpc-note zpc-color-{color_key}', 'data-zpc': 'true'},
    )
    p = ET.SubElement(aside, _ns_tag('p', root_tag))
    if label:
        strong = ET.SubElement(p, _ns_tag('strong', root_tag))
        strong.text = label
        strong.tail = f' {body}' if body else ''
    else:
        p.text = body
    return aside


def _find_first_deepest_match(
    root: ET.Element,
    pattern: re.Pattern[str],
) -> tuple[tuple[ET.Element, ET.Element, int] | None, int]:
    """Return ((parent, target_block, index_in_parent), match_count) in document order.

    Descends into a matching block only when a descendant BLOCK_TAGS element also
    matches, so the returned target is the deepest match inside the first matching
    branch rather than a later or deeper occurrence elsewhere in the chapter.
    """
    body = None
    for el in root.iter():
        if _local_tag(el.tag) == 'body':
            body = el
            break
    search_root = body if body is not None else root

    hits: list[tuple[ET.Element, ET.Element, int]] = []

    def walk(parent: ET.Element) -> bool:
        found_any = False
        for idx, child in enumerate(parent):
            if child.attrib.get('data-zpc') == 'true':
                continue
            tag = _local_tag(child.tag)
            if tag in BLOCK_TAGS:
                folded_txt = _fold(_element_text(child))
                if pattern.search(folded_txt):
                    found_any = True
                    child_matched = walk(child)
                    if not child_matched:
                        hits.append((parent, child, idx))
                    continue
            if walk(child):
                found_any = True
        return found_any

    walk(search_root)
    if not hits:
        return None, 0
    return hits[0], len(hits)


def _write_epub(src_zf: zipfile.ZipFile, out_path: pathlib.Path, replacements: dict[str, bytes]) -> pathlib.Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix('.tmp.epub')
    if tmp_path.exists():
        tmp_path.unlink()

    infos = src_zf.infolist()
    try:
        with zipfile.ZipFile(tmp_path, 'w') as dst:
            # EPUB spec: mimetype MUST be first entry and stored uncompressed.
            if 'mimetype' in src_zf.namelist():
                mi = zipfile.ZipInfo('mimetype')
                mi.compress_type = zipfile.ZIP_STORED
                dst.writestr(mi, src_zf.read('mimetype'))
            for info in infos:
                if info.filename == 'mimetype':
                    continue
                data = replacements.get(info.filename, src_zf.read(info.filename))
                new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                new_info.compress_type = info.compress_type
                new_info.external_attr = info.external_attr
                dst.writestr(new_info, data)
        return tmp_path
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def _replace_file(tmp_path: pathlib.Path, out_path: pathlib.Path) -> None:
    try:
        os.replace(tmp_path, out_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser(description='Extract EPUB chapters or insert/clean inline coach callout notes.')
    ap.add_argument('epub', help='Input EPUB path')
    ap.add_argument('plan_json', nargs='?', help='Annotation plan JSON (flat list or v2 {"items": [...]})')
    ap.add_argument('-o', '--output', help='Output file path (.json for --extract, .epub otherwise)')
    ap.add_argument('--extract', action='store_true', help='Extract spine chapters as UTF-8 JSON')
    ap.add_argument('--clean', action='store_true', help='Remove all injected data-zpc="true" notes and styles')
    ap.add_argument('--clean-first', action='store_true', help='Strip existing coach notes before inserting new ones')
    ap.add_argument('--backup', action='store_true', help='Create <epub>.bak-paper-coach if overwriting input in place')
    ap.add_argument('--dry-run', action='store_true', help='Validate and match without writing an output EPUB')
    ap.add_argument('--report', help='Write structured JSON report to this path')
    ap.add_argument('--json', action='store_true', help='Print JSON result to stdout')
    ap.add_argument('--strict', action='store_true', help='Exit 1 if any item misses or is invalid')
    args = ap.parse_args()

    epub_path = pathlib.Path(args.epub).expanduser().resolve()
    if not epub_path.is_file():
        print(f'[error] EPUB not found: {epub_path}', file=sys.stderr)
        return 2

    if args.extract:
        try:
            with zipfile.ZipFile(epub_path, 'r') as zf:
                chapters = _get_spine_chapters(zf)
                out = []
                for ch in chapters:
                    root = _parse_xhtml(zf.read(ch['href']))
                    title, text = _chapter_title_and_text(root, pathlib.PurePosixPath(ch['href']).stem)
                    out.append({
                        'chapter': ch['chapter'],
                        'href': ch['href'],
                        'title': title,
                        'chars': len(text),
                        'text': text,
                    })
        except Exception as e:
            print(f'[error] failed to extract EPUB: {e}', file=sys.stderr)
            return 1
        payload = json.dumps(out, ensure_ascii=False, indent=2)
        if args.output:
            pathlib.Path(args.output).write_text(payload + '\n', encoding='utf-8')
        else:
            print(payload)
        return 0

    if args.clean:
        out_path = pathlib.Path(args.output).expanduser().resolve() if args.output else epub_path.with_name(epub_path.stem + '.cleaned.epub')
        removed_total = 0
        replacements: dict[str, bytes] = {}
        tmp_path: pathlib.Path | None = None
        try:
            with zipfile.ZipFile(epub_path, 'r') as zf:
                for ch in _get_spine_chapters(zf):
                    root = _parse_xhtml(zf.read(ch['href']))
                    rem_notes, changed = _strip_zpc_detailed(root)
                    if changed:
                        removed_total += rem_notes
                        replacements[ch['href']] = _serialize_xhtml(root)
                if not args.dry_run:
                    tmp_path = _write_epub(zf, out_path, replacements)
            if tmp_path is not None:
                if out_path == epub_path and args.backup:
                    bak = pathlib.Path(str(epub_path) + '.bak-paper-coach')
                    if not bak.exists():
                        shutil.copy2(epub_path, bak)
                _replace_file(tmp_path, out_path)
        except Exception as e:
            print(f'[error] failed to clean EPUB: {e}', file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps({'ok': True, 'output': str(out_path), 'removed': removed_total}, ensure_ascii=False, indent=2))
        else:
            print(removed_total)
        return 0

    if not args.plan_json:
        print('[error] plan_json is required unless using --extract or --clean', file=sys.stderr)
        return 2

    try:
        plan = _load_plan(pathlib.Path(args.plan_json))
    except Exception as e:
        print(f'[error] cannot read plan: {e}', file=sys.stderr)
        return 1

    out_path = pathlib.Path(args.output).expanduser().resolve() if args.output else epub_path.with_name(epub_path.stem + '.annotated.epub')
    report = {
        'epub': str(epub_path),
        'output': str(out_path),
        'dry_run': args.dry_run,
        'total_items': len(plan),
        'matched': 0,
        'duplicate': 0,
        'missed': 0,
        'skipped': 0,
        'written_notes': 0,
        'items': [],
    }

    tmp_path: pathlib.Path | None = None
    try:
        with zipfile.ZipFile(epub_path, 'r') as zf:
            chapters = _get_spine_chapters(zf)
            parsed: dict[int, tuple[str, ET.Element]] = {}
            dirty: set[int] = set()
            for ch in chapters:
                root = _parse_xhtml(zf.read(ch['href']))
                if args.clean_first:
                    _, changed = _strip_zpc_detailed(root)
                    if changed:
                        dirty.add(ch['chapter'])
                parsed[ch['chapter']] = (ch['href'], root)

            for idx, item in enumerate(plan, 1):
                item_id = item.get('item_id')
                raw_phrase = item.get('phrase') if 'phrase' in item else item.get('anchor_text')
                ch_no = item.get('chapter')
                label, body, full_note = _extract_label_and_body(item)
                raw_color = item.get('color', 'green')
                color = raw_color if isinstance(raw_color, str) and raw_color in COLOR_HEX else 'green'

                if not isinstance(raw_phrase, str) or not raw_phrase.strip() or not full_note:
                    print(f'[warn] invalid item {idx}: phrase and note are required', file=sys.stderr)
                    report['skipped'] += 1
                    report['items'].append({'index': idx, 'item_id': item_id, 'status': 'invalid_item'})
                    continue

                pattern = _phrase_pattern(raw_phrase)
                if pattern is None:
                    report['skipped'] += 1
                    report['items'].append({'index': idx, 'item_id': item_id, 'status': 'invalid_item'})
                    continue

                if ch_no is not None:
                    if isinstance(ch_no, bool) or not isinstance(ch_no, int) or ch_no not in parsed:
                        print(f'[warn] chapter {ch_no!r} not in EPUB (1-{len(parsed)})', file=sys.stderr)
                        report['skipped'] += 1
                        report['items'].append({'index': idx, 'item_id': item_id, 'chapter': ch_no, 'status': 'invalid_chapter'})
                        continue
                    candidate_chapters = [ch_no]
                else:
                    candidate_chapters = sorted(parsed.keys())

                hit = None
                hit_chapter = None
                total_matches = 0
                for cnum in candidate_chapters:
                    _, root = parsed[cnum]
                    res, count = _find_first_deepest_match(root, pattern)
                    if res is not None:
                        if hit is None:
                            hit = res
                            hit_chapter = cnum
                        total_matches += count

                if hit is None or hit_chapter is None:
                    print(f"[warn] no match for phrase: {raw_phrase[:80]!r}", file=sys.stderr)
                    report['missed'] += 1
                    report['items'].append({'index': idx, 'item_id': item_id, 'chapter': ch_no, 'phrase': raw_phrase, 'status': 'miss'})
                    continue

                if total_matches > 1:
                    print(f"[warn] ambiguous phrase ({total_matches} matches), annotating first: {raw_phrase[:80]!r}", file=sys.stderr)

                parent, target, pos = hit
                _, root = parsed[hit_chapter]
                target_tag = _local_tag(target.tag)
                norm_note = ' '.join(full_note.split())

                # Deduplicate across all attached data-zpc asides and preserve insertion order.
                is_dup = False
                end_pos = pos + 1
                if target_tag in INLINE_APPEND_TAGS:
                    for c in target:
                        if c.attrib.get('data-zpc') == 'true':
                            if ' '.join(_element_text(c, ignore_zpc=False).split()) == norm_note:
                                is_dup = True
                                break
                else:
                    siblings = list(parent)
                    while end_pos < len(siblings) and siblings[end_pos].attrib.get('data-zpc') == 'true':
                        if ' '.join(_element_text(siblings[end_pos], ignore_zpc=False).split()) == norm_note:
                            is_dup = True
                            break
                        end_pos += 1

                entry = {
                    'index': idx,
                    'item_id': item_id,
                    'chapter': hit_chapter,
                    'matches': total_matches,
                }
                if total_matches > 1:
                    entry['ambiguous'] = True

                if is_dup:
                    report['duplicate'] += 1
                    entry['status'] = 'duplicate'
                    report['items'].append(entry)
                    continue

                aside = _make_aside(root.tag, color, label, body)
                if target_tag in INLINE_APPEND_TAGS:
                    target.append(aside)
                else:
                    parent.insert(end_pos, aside)
                _ensure_style(root)
                dirty.add(hit_chapter)
                report['matched'] += 1
                report['written_notes'] += 0 if args.dry_run else 1
                entry['status'] = 'matched'
                report['items'].append(entry)

            if not args.dry_run:
                replacements = {parsed[cnum][0]: _serialize_xhtml(parsed[cnum][1]) for cnum in dirty}
                tmp_path = _write_epub(zf, out_path, replacements)
        if tmp_path is not None:
            if out_path == epub_path and args.backup:
                bak = pathlib.Path(str(epub_path) + '.bak-paper-coach')
                if not bak.exists():
                    shutil.copy2(epub_path, bak)
            _replace_file(tmp_path, out_path)
    except Exception as e:
        print(f'[error] failed to annotate EPUB: {e}', file=sys.stderr)
        return 1

    if args.report:
        pathlib.Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(report['written_notes'])

    if args.strict and any(it['status'] in ('miss', 'invalid_item', 'invalid_chapter') for it in report['items']):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
