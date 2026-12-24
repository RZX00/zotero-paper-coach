#!/usr/bin/env python3
"""Convert a local HTML/Markdown file or public URL into a clean paginated PDF.

Designed for Zotero Paper Coach:
- Keeps images strictly inline with explicit width/height bounds (never floated).
- Leaves extra right margin for optional margin sticky-note icons.
- Adds subtle page numbers, metadata, and sequential PDF outline bookmarks.
- Optionally uses `defuddle` CLI when given a public http(s) URL; falls back to
  direct HTTP fetch (never bypasses logins or CAPTCHAs).
"""
from __future__ import annotations

import argparse
import codecs
import html as html_lib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.request

try:
    import pymupdf as fitz  # PyMuPDF 1.24.3+
except ImportError:
    import fitz

MAX_IMG_W = 450
MAX_IMG_H = 330

PRINT_CSS = """
body { font-family: serif; font-size: 10.5pt; line-height: 1.55; color: #1c1917; }
h1 { font-family: sans-serif; font-size: 19pt; margin: 0 0 8pt 0; color: #111827; }
h2 { font-family: sans-serif; font-size: 14pt; margin: 15pt 0 6pt 0; border-bottom: 1pt solid #d6d3d1; padding-bottom: 3pt; color: #111827; }
h3, h4 { font-family: sans-serif; font-size: 11.5pt; margin: 11pt 0 4pt 0; color: #292524; }
p { margin: 5pt 0; }
p.fig { margin: 9pt 0; text-align: center; }
ol, ul { margin: 5pt 0 8pt 16pt; }
li { margin: 3pt 0; }
blockquote { margin: 8pt 0; padding: 6pt 10pt; border-left: 3pt solid #0f5f5c; background-color: #f5f5f4; font-style: italic; }
pre { font-family: monospace; font-size: 8.5pt; background-color: #f5f5f4; padding: 6pt 8pt; margin: 6pt 0; white-space: pre-wrap; }
code { font-family: monospace; font-size: 9pt; background-color: #f5f5f4; }
.meta { font-size: 9pt; color: #57534e; margin-bottom: 10pt; }
a { color: #0f5f5c; text-decoration: none; }
"""


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def _inline_md(text: str) -> str:
    # Escape HTML first, then apply safe inline markdown formatting.
    s = html_lib.escape(text, quote=False)
    # Images ![alt](src)
    s = re.sub(
        r'!\[([^\]]*)\]\(([^)\s]+)\)',
        lambda m: f'<img src="{html_lib.escape(m.group(2), quote=True)}" alt="{html_lib.escape(m.group(1), quote=True)}"/>',
        s,
    )
    # Links [text](url)
    s = re.sub(
        r'\[([^\]]+)\]\(([^)\s]+)\)',
        lambda m: f'<a href="{html_lib.escape(m.group(2), quote=True)}">{m.group(1)}</a>',
        s,
    )
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)', r'<em>\1</em>', s)
    return s


def markdown_to_html(md_text: str) -> str:
    lines = md_text.splitlines()
    out: list[str] = []
    in_code = False
    code_buf: list[str] = []
    list_tag: str | None = None
    para_buf: list[str] = []
    quote_buf: list[str] = []

    def flush_para() -> None:
        if para_buf:
            joined = ' '.join(p.strip() for p in para_buf)
            if re.fullmatch(r'<img [^>]+/>', _inline_md(joined)):
                out.append(f'<p class="fig">{_inline_md(joined)}</p>')
            else:
                out.append(f'<p>{_inline_md(joined)}</p>')
            para_buf.clear()

    def flush_quote() -> None:
        if quote_buf:
            out.append('<blockquote>' + ''.join(f'<p>{_inline_md(q)}</p>' for q in quote_buf) + '</blockquote>')
            quote_buf.clear()

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            out.append(f'</{list_tag}>')
            list_tag = None

    for raw in lines:
        line = raw.rstrip()
        if line.strip().startswith('```'):
            flush_para()
            flush_quote()
            close_list()
            if in_code:
                out.append('<pre><code>' + html_lib.escape('\n'.join(code_buf)) + '</code></pre>')
                code_buf.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue

        stripped = line.strip()
        if not stripped:
            flush_para()
            flush_quote()
            close_list()
            continue

        m_head = re.match(r'^(#{1,4})\s+(.*)$', stripped)
        if m_head:
            flush_para()
            flush_quote()
            close_list()
            lvl = len(m_head.group(1))
            out.append(f'<h{lvl}>{_inline_md(m_head.group(2).strip())}</h{lvl}>')
            continue

        if re.match(r'^---+$', stripped):
            flush_para()
            flush_quote()
            close_list()
            continue

        if stripped.startswith('>'):
            flush_para()
            close_list()
            quote_buf.append(stripped[1:].strip())
            continue
        flush_quote()

        m_ul = re.match(r'^[-*+]\s+(.*)$', stripped)
        m_ol = re.match(r'^\d+\.\s+(.*)$', stripped)
        if m_ul or m_ol:
            flush_para()
            want = 'ul' if m_ul else 'ol'
            if list_tag != want:
                close_list()
                list_tag = want
                out.append(f'<{want}>')
            item_text = (m_ul or m_ol).group(1).strip()
            out.append(f'<li>{_inline_md(item_text)}</li>')
            continue
        close_list()

        if re.fullmatch(r'!\[[^\]]*\]\([^)\s]+\)', stripped):
            flush_para()
            out.append(f'<p class="fig">{_inline_md(stripped)}</p>')
            continue

        para_buf.append(stripped)

    flush_para()
    flush_quote()
    close_list()
    if in_code and code_buf:
        out.append('<pre><code>' + html_lib.escape('\n'.join(code_buf)) + '</code></pre>')
    return '\n'.join(out)


def _extract_headings(html_body: str) -> list[tuple[int, str]]:
    headings: list[tuple[int, str]] = []
    for m in re.finditer(r'<h([1-3])[^>]*>(.*?)</h\1>', html_body, re.S | re.I):
        level = int(m.group(1))
        text = re.sub(r'<[^>]+>', '', m.group(2))
        text = ' '.join(html_lib.unescape(text).split())
        if text:
            headings.append((level, text))
    return headings


def _clean_html_body(raw_html: str, base_dir: pathlib.Path | None) -> tuple[str, str, int]:
    title_match = re.search(r'<title[^>]*>(.*?)</title>', raw_html, re.S | re.I)
    detected_title = ' '.join(html_lib.unescape(title_match.group(1)).split()) if title_match else ''

    body_match = re.search(r'<body[^>]*>(.*)</body>', raw_html, re.S | re.I)
    body = body_match.group(1) if body_match else raw_html
    body = re.sub(r'<script[^>]*>.*?</script>', '', body, flags=re.S | re.I)
    body = re.sub(r'<style[^>]*>.*?</style>', '', body, flags=re.S | re.I)
    body = re.sub(r'</?(?:article|section|nav|main|header|footer)[^>]*>', '', body, flags=re.I)
    body = re.sub(r'<p>\s*<br\s*/?>\s*</p>', '', body, flags=re.I)
    body = re.sub(r'<p>\s*<br\s*/?>', '<p>', body, flags=re.I)
    body = re.sub(r'<br\s*/?>\s*</p>', '</p>', body, flags=re.I)
    body = re.sub(r'(<br\s*/?>\s*){2,}', '</p><p>', body, flags=re.I)

    missing_remote_images = 0

    def scale_img(m: re.Match[str]) -> str:
        nonlocal missing_remote_images
        tag = m.group(0)
        src_m = re.search(r'(?<![-\w])src=(?:"([^"]+)"|\'([^\']+)\'|([^\s>"\']+))', tag, re.I)
        if not src_m:
            return tag
        src = html_lib.unescape(src_m.group(1) or src_m.group(2) or src_m.group(3))
        if src.startswith(('http://', 'https://', '//')) or (base_dir is None and not src.startswith('data:')):
            missing_remote_images += 1
        elif base_dir is not None and not src.startswith('data:'):
            img_path = (base_dir / src).resolve()
            if img_path.is_file():
                try:
                    pix = fitz.Pixmap(str(img_path))
                    scale = min(MAX_IMG_W / max(pix.width, 1), MAX_IMG_H / max(pix.height, 1), 1.0)
                    rw, rh = max(1, int(pix.width * scale)), max(1, int(pix.height * scale))
                    return f'<img src="{html_lib.escape(src, quote=True)}" width="{rw}" height="{rh}"/>'
                except Exception:
                    pass
        return f'<img src="{html_lib.escape(src, quote=True)}"/>'

    body = re.sub(
        r'<figure[^>]*>\s*(<img[^>]+/?>)\s*(?:<figcaption[^>]*>(.*?)</figcaption>\s*)?</figure>',
        lambda m: f'<p class="fig">{m.group(1)}</p>'
                  + (f'<p class="meta" style="text-align:center">{m.group(2)}</p>' if m.group(2) else ''),
        body,
        flags=re.S | re.I,
    )
    body = re.sub(r'<img[^>]+/?>', scale_img, body, flags=re.I)
    return body, detected_title, missing_remote_images


def _decode_http_bytes(raw_bytes: bytes, header_charset: str | None) -> str:
    declared: list[str] = []
    if header_charset:
        declared.append(header_charset.strip())
    head_probe = raw_bytes[:4096].decode('latin-1', errors='ignore')
    m_meta = re.search(
        r'<meta[^>]+charset=["\']?\s*([A-Za-z0-9._-]+)',
        head_probe,
        re.I,
    )
    if m_meta:
        declared.append(m_meta.group(1).strip())

    normalized_declared: list[str] = []
    for enc in declared:
        norm = 'gb18030' if enc.lower() in ('gb2312', 'gbk') else enc
        if norm not in normalized_declared:
            normalized_declared.append(norm)

    candidates = list(normalized_declared)
    if 'utf-8' not in [c.lower() for c in candidates]:
        candidates.append('utf-8')
    for enc in candidates:
        try:
            return raw_bytes.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue

    for enc in normalized_declared:
        try:
            codecs.lookup(enc)
            return raw_bytes.decode(enc, errors='replace')
        except LookupError:
            continue
    return raw_bytes.decode('utf-8', errors='replace')


def _fetch_url(url: str) -> tuple[str, str]:
    defuddle = shutil.which('defuddle')
    # On Windows npm wrappers (.cmd/.bat) pass arguments through cmd.exe, so skip
    # defuddle when a URL contains shell metacharacters to prevent command injection.
    unsafe_for_cmd = bool(
        defuddle
        and defuddle.lower().endswith(('.cmd', '.bat'))
        and any(c in url for c in '&|<>^%!"()\r\n')
    )
    if defuddle and not unsafe_for_cmd:
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            r = subprocess.run(
                [defuddle, 'parse', url, '--md'],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=45,
                creationflags=flags,
            )
            if r.returncode == 0 and r.stdout.strip():
                return markdown_to_html(r.stdout), url
        except Exception:
            pass
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 zotero-paper-coach'})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw_bytes = resp.read()
        charset = resp.headers.get_content_charset() if getattr(resp, 'headers', None) else None
    return _decode_http_bytes(raw_bytes, charset), url


MAX_PAGES = 500


def render_pdf(
    body_html: str,
    out_pdf: pathlib.Path,
    base_dir: pathlib.Path | None = None,
    title: str = '',
    author: str = '',
    missing_remote_images: int = 0,
) -> dict:
    clean_html = f'<!DOCTYPE html><html><head><meta charset="utf-8"/></head><body>{body_html}</body></html>'
    archive = fitz.Archive(str(base_dir)) if base_dir is not None else None
    story = fitz.Story(html=clean_html, user_css=PRINT_CSS, archive=archive)

    mediabox = fitz.paper_rect('a4')
    # Extra right margin (68pt) leaves breathing room for optional margin icons.
    where = mediabox + (54, 52, -68, -52)

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp_raw = out_pdf.with_suffix('.raw.tmp.pdf')
    tmp_final = out_pdf.with_suffix('.final.tmp.pdf')
    for p in (tmp_raw, tmp_final):
        if p.exists():
            p.unlink()

    writer = fitz.DocumentWriter(str(tmp_raw))
    pages_written = 0
    try:
        more = 1
        while more:
            if pages_written >= MAX_PAGES:
                raise RuntimeError(
                    f'PDF pagination exceeded {MAX_PAGES} pages (possible oversized table cell or unbreakable block)'
                )
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            pages_written += 1
    except Exception:
        try:
            writer.close()
        except Exception:
            pass
        del writer, story
        for p in (tmp_raw, tmp_final):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
        raise
    else:
        writer.close()
        del writer, story

    headings = _extract_headings(body_html)
    doc = fitz.open(str(tmp_raw))
    succeeded = False
    try:
        total = doc.page_count
        for idx, page in enumerate(doc, 1):
            page.insert_text(
                (mediabox.x1 - 102, 815),
                f'p. {idx} / {total}',
                fontname='helv',
                fontsize=8.5,
                color=(0.45, 0.43, 0.40),
            )

        norm_pages = [
            ' '.join(unicodedata.normalize('NFKC', doc[pno].get_text('text')).split()).lower()
            for pno in range(total)
        ]
        toc: list[list] = []
        cursor = 0
        for lvl, htext in headings:
            needle = ' '.join(unicodedata.normalize('NFKC', htext).split()).lower()
            if not needle:
                continue
            for pno in range(cursor, total):
                if needle in norm_pages[pno]:
                    toc.append([lvl, htext, pno + 1])
                    cursor = pno
                    break

        meta = {}
        if title:
            meta['title'] = title
        if author:
            meta['author'] = author
        if meta:
            doc.set_metadata(meta)
        if toc:
            # Ensure TOC starts at level 1 and never jumps deeper than +1 level (PyMuPDF requirement).
            base_lvl = min(e[0] for e in toc)
            normalized_toc: list[list] = []
            prev_lvl = 0
            for raw_lvl, htext, pno in toc:
                rel = max(1, raw_lvl - base_lvl + 1)
                clamped = 1 if prev_lvl == 0 else min(rel, prev_lvl + 1)
                normalized_toc.append([clamped, htext, pno])
                prev_lvl = clamped
            doc.set_toc(normalized_toc)

        doc.save(str(tmp_final), garbage=4, deflate=True)
        img_count = sum(len(p.get_images()) for p in doc)
        char_count = sum(len(p.get_text('text')) for p in doc)
        toc_count = len(doc.get_toc())
        succeeded = True
    finally:
        doc.close()
        if not succeeded:
            for p in (tmp_raw, tmp_final):
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass

    try:
        os.replace(str(tmp_final), str(out_pdf))
    finally:
        for p in (tmp_raw, tmp_final):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass

    return {
        'ok': True,
        'output': str(out_pdf),
        'pages': total,
        'images': img_count,
        'missing_remote_images': missing_remote_images,
        'chars': char_count,
        'toc_entries': toc_count,
        'title': title,
    }


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser(description='Convert HTML, Markdown, or a public URL into a clean PDF.')
    ap.add_argument('source', help='Local .html/.htm/.md file path or public http(s) URL')
    ap.add_argument('-o', '--output', required=True, help='Output PDF path')
    ap.add_argument('--title', help='PDF document title metadata')
    ap.add_argument('--author', help='PDF document author metadata')
    ap.add_argument('--json', action='store_true', help='Print JSON summary to stdout')
    args = ap.parse_args()

    src = args.source.strip()
    out_pdf = pathlib.Path(args.output).expanduser().resolve()
    base_dir: pathlib.Path | None = None
    detected_title = ''

    try:
        missing_remote_images = 0
        if src.startswith(('http://', 'https://')):
            raw, _ = _fetch_url(src)
            body_html, detected_title, missing_remote_images = _clean_html_body(raw, None)
        else:
            src_path = pathlib.Path(src).expanduser().resolve()
            if not src_path.is_file():
                print(f'[error] source file not found: {src_path}', file=sys.stderr)
                return 2
            base_dir = src_path.parent
            raw = src_path.read_text(encoding='utf-8-sig')
            if src_path.suffix.lower() in ('.md', '.markdown'):
                body_html = markdown_to_html(raw)
                body_html, _, missing_remote_images = _clean_html_body(body_html, base_dir)
                h1 = re.search(r'<h1[^>]*>(.*?)</h1>', body_html, re.S | re.I)
                if h1:
                    detected_title = ' '.join(html_lib.unescape(re.sub(r'<[^>]+>', '', h1.group(1))).split())
            elif src_path.suffix.lower() in ('.html', '.htm'):
                body_html, detected_title, missing_remote_images = _clean_html_body(raw, base_dir)
            else:
                print(f'[error] unsupported source extension: {src_path.suffix}', file=sys.stderr)
                return 2

        result = render_pdf(
            body_html,
            out_pdf,
            base_dir=base_dir,
            title=args.title or detected_title or out_pdf.stem,
            author=args.author or '',
            missing_remote_images=missing_remote_images,
        )
    except Exception as e:
        print(f'[error] failed to build PDF: {e}', file=sys.stderr)
        return 1

    if result.get('missing_remote_images', 0) > 0:
        print(
            f"[warn] {result['missing_remote_images']} remote image(s) skipped (download locally to embed in PDF)",
            file=sys.stderr,
        )

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Wrote {result['output']} ({result['pages']} pages, {result['images']} images, {result['toc_entries']} bookmarks)")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
