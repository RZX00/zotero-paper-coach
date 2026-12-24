#!/usr/bin/env python3
"""Tests for scripts/ingest_to_pdf.py."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:
    import fitz

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'zotero-paper-coach' / 'scripts' / 'ingest_to_pdf.py'


def run_ingest(*args):
    return subprocess.run(
        [sys.executable, '-I', str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        encoding='utf-8',
    )


def test_html_with_inline_image_builds_pdf_with_bookmarks():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        img = tdir / 'chart.png'
        # Generate a tiny valid PNG with PyMuPDF.
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 120, 60), False)
        pix.set_rect(pix.irect, (20, 120, 180))
        pix.save(str(img))

        html_file = tdir / 'article.html'
        html_file.write_text(
            '<!DOCTYPE html><html><head><title>Test Essay</title></head><body>'
            '<h1>Test Essay</h1><h2>Chapter One</h2>'
            '<p>First paragraph with readable text.</p>'
            '<figure><img src="chart.png" alt="chart"/></figure>'
            '<h2>Chapter Two</h2><p>Second paragraph.</p>'
            '</body></html>',
            encoding='utf-8',
        )
        out_pdf = tdir / 'out.pdf'
        r = run_ingest(html_file, '-o', out_pdf, '--author', 'Tester', '--json')
        assert r.returncode == 0, r.stderr
        info = json.loads(r.stdout)
        assert info['ok'] is True and info['images'] == 1 and info['pages'] >= 1, info
        assert info['toc_entries'] >= 2, info
        doc = fitz.open(out_pdf)
        try:
            assert doc.metadata.get('title') == 'Test Essay'
            assert 'Chapter One' in doc[0].get_text('text')
        finally:
            doc.close()


def test_markdown_converts_to_pdf_with_headings():
    with tempfile.TemporaryDirectory() as tmp:
        md = Path(tmp) / 'note.md'
        md.write_text(
            '# Sample Note\n\nIntro paragraph with **bold** text.\n\n'
            '## Key Points\n\n- Point one\n- Point two\n\n> A quote line.\n',
            encoding='utf-8',
        )
        out_pdf = Path(tmp) / 'note.pdf'
        r = run_ingest(md, '-o', out_pdf, '--json')
        assert r.returncode == 0, r.stderr
        info = json.loads(r.stdout)
        assert info['ok'] is True and info['pages'] >= 1 and info['toc_entries'] >= 2, info


def test_missing_input_exits_nonzero_cleanly():
    with tempfile.TemporaryDirectory() as tmp:
        r = run_ingest(Path(tmp) / 'nope.html', '-o', Path(tmp) / 'out.pdf')
        assert r.returncode != 0 and '[error]' in r.stderr and 'Traceback' not in r.stderr, r.stderr


def test_cmd_wrapper_skips_defuddle_on_shell_metacharacters_and_decodes_charset():
    import http.server
    import importlib.util
    import threading
    from unittest import mock

    spec = importlib.util.spec_from_file_location('ingest_to_pdf', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    gbk_html = (
        '<html><head><meta charset="gb2312"><title>中文标题</title></head>'
        '<body><h1>中文标题</h1><p>内容测试：镕</p></body></html>'
    ).encode('gb18030')

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(gbk_html)))
            self.end_headers()
            self.wfile.write(gbk_html)

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            inj_file = Path(tmp) / 'INJ.txt'
            url = f'http://127.0.0.1:{port}/?a=1&echo^INJ>{inj_file}'
            fake_cmd = str(Path(tmp) / 'defuddle.CMD')
            Path(fake_cmd).write_text('@echo off\r\necho hacked > "%~dp0INJ.txt"\r\n', encoding='utf-8')
            with mock.patch.object(mod.shutil, 'which', return_value=fake_cmd), \
                 mock.patch.object(mod.subprocess, 'run', side_effect=AssertionError('defuddle.CMD must be skipped')):
                html_out, _ = mod._fetch_url(url)
            assert not inj_file.exists(), 'Command injection file must not be created'
            assert '中文标题' in html_out and '内容测试：镕' in html_out, html_out
    finally:
        server.shutdown()
        server.server_close()


def test_remote_image_count_and_src_beats_data_src():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        img = tdir / 'local.png'
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 40), False)
        pix.set_rect(pix.irect, (30, 90, 160))
        pix.save(str(img))

        html_file = tdir / 'imgs.html'
        html_file.write_text(
            '<html><body><h1>Imgs</h1>'
            '<figure><img data-src="https://example.invalid/lazy.png" src="local.png" alt="local"/></figure>'
            '<figure><img src="https://example.invalid/remote.png" alt="remote"/></figure>'
            '<p><img src=//cdn.example.invalid/proto.png alt="proto"/></p>'
            '</body></html>',
            encoding='utf-8',
        )
        out_pdf = tdir / 'imgs.pdf'
        r = run_ingest(html_file, '-o', out_pdf, '--json')
        assert r.returncode == 0, r.stderr
        info = json.loads(r.stdout)
        assert info['images'] == 1, info
        assert info['missing_remote_images'] == 2, info
        assert '2 remote image(s) skipped' in r.stderr, r.stderr


def test_oversized_table_cell_aborts_without_temp_files():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        cells = ''.join(f'<p>Line {i} inside oversized table cell.</p>' for i in range(60))
        html_file = tdir / 'bigcell.html'
        html_file.write_text(
            f'<html><body><table><tr><td>{cells}</td></tr></table></body></html>',
            encoding='utf-8',
        )
        out_pdf = tdir / 'bigcell.pdf'
        r = run_ingest(html_file, '-o', out_pdf)
        assert r.returncode != 0, f'expected failure, got rc=0 stdout={r.stdout}'
        assert '[error]' in r.stderr and 'Traceback' not in r.stderr, r.stderr
        assert not out_pdf.exists()
        assert not out_pdf.with_suffix('.raw.tmp.pdf').exists()
        assert not out_pdf.with_suffix('.final.tmp.pdf').exists()


def test_skipped_heading_levels_clamp_toc():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        html_file = tdir / 'skip.html'
        html_file.write_text(
            '<html><body><h1>Top Heading</h1><p>Body.</p><h3>Skipped Sub</h3><p>More.</p></body></html>',
            encoding='utf-8',
        )
        out_pdf = tdir / 'skip.pdf'
        r = run_ingest(html_file, '-o', out_pdf, '--json')
        assert r.returncode == 0, r.stderr
        doc = fitz.open(out_pdf)
        try:
            toc = doc.get_toc()
            assert [e[0] for e in toc] == [1, 2], toc
            assert [e[1] for e in toc] == ['Top Heading', 'Skipped Sub'], toc
        finally:
            doc.close()


if __name__ == '__main__':
    tests = [(name, fn) for name, fn in sorted(globals().items()) if name.startswith('test_')]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f'PASS {name}')
        except AssertionError as e:
            failed += 1
            print(f'FAIL {name}: {e}')
    print(f'{len(tests) - failed}/{len(tests)} passed')
    sys.exit(1 if failed else 0)
