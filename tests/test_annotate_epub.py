#!/usr/bin/env python3
"""Tests for scripts/annotate_epub.py (stdlib only)."""
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'zotero-paper-coach' / 'scripts' / 'annotate_epub.py'


def make_fixture_epub(path: Path) -> None:
    container = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
        '</container>'
    )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Fixture Book</dc:title></metadata>'
        '<manifest>'
        '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
        '</manifest>'
        '<spine><itemref idref="ch1"/><itemref idref="ch2"/></spine>'
        '</package>'
    )
    ch1 = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch1</title></head><body>'
        '<h1>Chapter One</h1>'
        '<p>This uses &ldquo;repeatability&rdquo;&nbsp;to measure growth.</p>'
        '<p>Second paragraph about marginal customers.</p>'
        '</body></html>'
    )
    ch2 = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch2</title></head><body>'
        '<h1>第二章</h1>'
        '<p>这是一段测试中文换行的正文内容。</p>'
        '</body></html>'
    )
    with zipfile.ZipFile(path, 'w') as zf:
        mi = zipfile.ZipInfo('mimetype')
        mi.compress_type = zipfile.ZIP_STORED
        zf.writestr(mi, b'application/epub+zip')
        zf.writestr('META-INF/container.xml', container.encode('utf-8'))
        zf.writestr('OEBPS/content.opf', opf.encode('utf-8'))
        zf.writestr('OEBPS/ch1.xhtml', ch1.encode('utf-8'))
        zf.writestr('OEBPS/ch2.xhtml', ch2.encode('utf-8'))


def run_epub(*args):
    return subprocess.run(
        [sys.executable, '-I', str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        encoding='utf-8',
    )


def test_extract_annotate_dedup_and_clean():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        epub = tdir / 'book.epub'
        make_fixture_epub(epub)

        # 1. Extract chapters
        outline = tdir / 'outline.json'
        r = run_epub(epub, '--extract', '-o', outline)
        assert r.returncode == 0, r.stderr
        chapters = json.loads(outline.read_text(encoding='utf-8'))
        assert [c['chapter'] for c in chapters] == [1, 2], chapters
        assert 'Chapter One' in chapters[0]['title'] and '第二章' in chapters[1]['title'], chapters

        # 2. Annotate (v2 plan object, curly quotes folded to straight quotes + CJK)
        plan_path = tdir / 'plan.json'
        plan = {
            'version': '2.0',
            'items': [
                {
                    'item_id': 'e1',
                    'chapter': 1,
                    'anchor_text': 'uses "repeatability" to measure',
                    'color': 'green',
                    'note_label': '[词解]',
                    'note_content': '可重复性 = 不用每个客户重做一套。',
                },
                {
                    'item_id': 'e2',
                    'anchor_text': '测试中文换行',
                    'color': 'yellow',
                    'note_label': '[核心]',
                    'note_content': '中文跨章检索也能定位。',
                },
            ],
        }
        plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')

        # Dry run leaves no output file
        out_epub = tdir / 'book.annotated.epub'
        rd = run_epub(epub, plan_path, '-o', out_epub, '--dry-run', '--json', '--strict')
        assert rd.returncode == 0, rd.stderr
        assert not out_epub.exists()
        assert json.loads(rd.stdout)['matched'] == 2

        # Real write
        rw = run_epub(epub, plan_path, '-o', out_epub, '--json', '--strict')
        assert rw.returncode == 0, rw.stderr
        rep = json.loads(rw.stdout)
        assert rep['written_notes'] == 2 and rep['matched'] == 2, rep

        # Verify EPUB spec: mimetype first and uncompressed
        with zipfile.ZipFile(out_epub, 'r') as zf:
            infos = zf.infolist()
            assert infos[0].filename == 'mimetype' and infos[0].compress_type == zipfile.ZIP_STORED
            ch1_xml = zf.read('OEBPS/ch1.xhtml').decode('utf-8')
            ch2_xml = zf.read('OEBPS/ch2.xhtml').decode('utf-8')
            assert 'data-zpc="true"' in ch1_xml and '[词解]' in ch1_xml, ch1_xml
            assert 'data-zpc="true"' in ch2_xml and '[核心]' in ch2_xml, ch2_xml
            assert 'zpc-color-green' in ch1_xml and 'zpc-color-yellow' in ch2_xml

        # 3. Idempotent re-run produces 0 new notes (2 duplicates)
        rdup = run_epub(out_epub, plan_path, '-o', tdir / 'book2.epub', '--json')
        assert rdup.returncode == 0, rdup.stderr
        rep_dup = json.loads(rdup.stdout)
        assert rep_dup['written_notes'] == 0 and rep_dup['duplicate'] == 2, rep_dup

        # 4. Clean strips all injected notes and styles; removed counts notes only (not <style>)
        cleaned = tdir / 'book.cleaned.epub'
        rc = run_epub(out_epub, '--clean', '-o', cleaned, '--json')
        assert rc.returncode == 0, rc.stderr
        assert json.loads(rc.stdout)['removed'] == 2
        with zipfile.ZipFile(cleaned, 'r') as zf:
            assert 'data-zpc="true"' not in zf.read('OEBPS/ch1.xhtml').decode('utf-8')
            assert 'data-zpc="true"' not in zf.read('OEBPS/ch2.xhtml').decode('utf-8')


def _make_custom_epub(path: Path, ch1_bytes: bytes) -> None:
    container = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
        '</container>'
    )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Custom Book</dc:title></metadata>'
        '<manifest><item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
        '<spine><itemref idref="ch1"/></spine>'
        '</package>'
    )
    with zipfile.ZipFile(path, 'w') as zf:
        mi = zipfile.ZipInfo('mimetype')
        mi.compress_type = zipfile.ZIP_STORED
        zf.writestr(mi, b'application/epub+zip')
        zf.writestr('META-INF/container.xml', container.encode('utf-8'))
        zf.writestr('OEBPS/content.opf', opf.encode('utf-8'))
        zf.writestr('OEBPS/ch1.xhtml', ch1_bytes)


def test_first_match_not_last_or_deeper():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        epub = tdir / 'first.epub'
        ch1 = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>First</title></head><body>'
            '<h1>PMF Guide</h1>'
            '<div class="wrap">'
            '<p>First PMF definition.</p>'
            '<p>Second PMF mention.</p>'
            '</div>'
            '<ul><li>Third PMF mention.</li></ul>'
            '</body></html>'
        ).encode('utf-8')
        _make_custom_epub(epub, ch1)
        plan = tdir / 'plan.json'
        plan.write_text(json.dumps([
            {'anchor_text': 'PMF', 'chapter': 1, 'color': 'green', 'note': '[词解] 产品市场契合。'}
        ], ensure_ascii=False), encoding='utf-8')
        out = tdir / 'out.epub'
        r = run_epub(epub, plan, '-o', out, '--json', '--strict')
        assert r.returncode == 0, r.stderr
        assert 'ambiguous phrase (4 matches)' in r.stderr, r.stderr
        rep = json.loads(r.stdout)
        assert rep['items'][0]['matches'] == 4, rep
        with zipfile.ZipFile(out, 'r') as zf:
            xml = zf.read('OEBPS/ch1.xhtml').decode('utf-8')
        h1_idx = xml.index('PMF Guide</h1>')
        aside_idx = xml.index('<aside class="zpc-note')
        first_p_idx = xml.index('First PMF definition.')
        assert h1_idx < aside_idx < first_p_idx, xml


def test_first_match_counts_three_body_occurrences_and_beats_deeper_li():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        epub = tdir / 'body3.epub'
        ch1 = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Body</title></head><body>'
            '<h1>Intro</h1>'
            '<div class="wrap">'
            '<p>First PMF definition.</p>'
            '<p>Second PMF mention.</p>'
            '</div>'
            '<ul><li>Third PMF mention.</li></ul>'
            '</body></html>'
        ).encode('utf-8')
        _make_custom_epub(epub, ch1)
        plan = tdir / 'plan.json'
        plan.write_text(json.dumps([
            {'anchor_text': 'PMF', 'chapter': 1, 'color': 'green', 'note': '[词解] 产品市场契合。'}
        ], ensure_ascii=False), encoding='utf-8')
        out = tdir / 'out.epub'
        r = run_epub(epub, plan, '-o', out, '--json', '--strict')
        assert r.returncode == 0, r.stderr
        rep = json.loads(r.stdout)
        assert rep['items'][0]['matches'] == 3 and rep['items'][0]['ambiguous'] is True, rep
        with zipfile.ZipFile(out, 'r') as zf:
            xml = zf.read('OEBPS/ch1.xhtml').decode('utf-8')
        p1_idx = xml.index('First PMF definition.')
        aside_idx = xml.index('<aside class="zpc-note')
        p2_idx = xml.index('Second PMF mention.')
        assert p1_idx < aside_idx < p2_idx, xml


def test_multiple_notes_same_block_order_and_dedup_plus_td_dd():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        epub = tdir / 'multi.epub'
        ch1 = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Multi</title></head><body>'
            '<p>Shared paragraph about CAC and LTV.</p>'
            '<table><tr><td>Table churn metric</td></tr></table>'
            '<dl><dt>NDR</dt><dd>Net dollar retention definition.</dd></dl>'
            '</body></html>'
        ).encode('utf-8')
        _make_custom_epub(epub, ch1)
        plan = tdir / 'plan.json'
        plan.write_text(json.dumps([
            {'anchor_text': 'Shared paragraph', 'chapter': 1, 'color': 'green', 'note': '[词解] NOTE_A'},
            {'anchor_text': 'Shared paragraph', 'chapter': 1, 'color': 'yellow', 'note': '[核心] NOTE_B'},
            {'anchor_text': 'Table churn metric', 'chapter': 1, 'color': 'blue', 'note': '[证据] NOTE_TD'},
            {'anchor_text': 'Net dollar retention', 'chapter': 1, 'color': 'green', 'note': '[词解] NOTE_DD'},
        ], ensure_ascii=False), encoding='utf-8')
        out = tdir / 'out.epub'
        r1 = run_epub(epub, plan, '-o', out, '--json', '--strict')
        assert r1.returncode == 0, r1.stderr
        assert json.loads(r1.stdout)['written_notes'] == 4

        with zipfile.ZipFile(out, 'r') as zf:
            xml = zf.read('OEBPS/ch1.xhtml').decode('utf-8')
        assert xml.index('NOTE_A') < xml.index('NOTE_B'), xml
        assert 'NOTE_TD' in xml and 'NOTE_DD' in xml, xml
        # Ensure NOTE_TD sits inside <td>...</td>, not outside <td>
        assert xml.index('Table churn metric') < xml.index('NOTE_TD') < xml.index('</td>'), xml
        assert xml.index('Net dollar retention') < xml.index('NOTE_DD') < xml.index('</dd>'), xml

        # Re-running the same plan must deduplicate all 4 notes
        out2 = tdir / 'out2.epub'
        r2 = run_epub(out, plan, '-o', out2, '--json', '--strict')
        assert r2.returncode == 0, r2.stderr
        rep2 = json.loads(r2.stdout)
        assert rep2['written_notes'] == 0 and rep2['duplicate'] == 4, rep2


def test_inplace_write_with_backup_and_exact_clean_count():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        epub = tdir / 'inplace.epub'
        make_fixture_epub(epub)
        orig_bytes = epub.read_bytes()
        plan = tdir / 'plan.json'
        plan.write_text(json.dumps([
            {'anchor_text': 'repeatability', 'chapter': 1, 'color': 'green', 'note': '[词解] N1'},
            {'anchor_text': '测试中文换行', 'chapter': 2, 'color': 'yellow', 'note': '[核心] N2'},
        ], ensure_ascii=False), encoding='utf-8')

        r = run_epub(epub, plan, '-o', epub, '--backup', '--json', '--strict')
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout)['written_notes'] == 2
        bak = Path(str(epub) + '.bak-paper-coach')
        assert bak.is_file() and bak.read_bytes() == orig_bytes

        rc = run_epub(epub, '--clean', '-o', epub, '--json')
        assert rc.returncode == 0, rc.stderr
        assert json.loads(rc.stdout)['removed'] == 2
        with zipfile.ZipFile(epub, 'r') as zf:
            assert 'data-zpc="true"' not in zf.read('OEBPS/ch1.xhtml').decode('utf-8')
            assert 'data-zpc="true"' not in zf.read('OEBPS/ch2.xhtml').decode('utf-8')


def test_non_utf8_xml_encoding_and_leaf_extract_without_duplication():
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        epub = tdir / 'gbk.epub'
        ch1 = (
            '<?xml version="1.0" encoding="gbk"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>GBK</title></head><body>'
            '<h1>中文章节</h1>'
            '<div>叶子文本块</div>'
            '<blockquote><p>引用正文不重复</p></blockquote>'
            '<table><tr><td>表格内容</td></tr></table>'
            '<dl><dt>术语</dt><dd>解释文字</dd></dl>'
            '</body></html>'
        ).encode('gbk')
        _make_custom_epub(epub, ch1)
        outline = tdir / 'outline.json'
        r = run_epub(epub, '--extract', '-o', outline)
        assert r.returncode == 0, r.stderr
        data = json.loads(outline.read_text(encoding='utf-8'))
        txt = data[0]['text']
        assert '\ufffd' not in txt, txt
        for needle in ('叶子文本块', '表格内容', '术语', '解释文字'):
            assert needle in txt, txt
        assert txt.count('引用正文不重复') == 1, txt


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
