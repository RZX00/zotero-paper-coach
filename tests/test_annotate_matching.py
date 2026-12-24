#!/usr/bin/env python3
"""Regression tests for phrase matching in scripts/annotate_pdf.py.

Run from the repo root (no test framework needed; pytest also collects it):

    uv run --with pymupdf python tests/test_annotate_matching.py

The fixture PDF is generated at run time. PyMuPDF's bundled 'cjk' font has the
U+FB01/U+FB02 glyphs, so the page text really contains single ligature
characters, like a LaTeX-typeset paper does, and a phrase spelled 'fi'
cannot be found by a plain search. Lines are placed by hand, so the
'prompt-' / 'based' break is a real end-of-line hyphenation.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:
    import fitz

SCRIPT = Path(__file__).resolve().parent.parent / 'zotero-paper-coach' / 'scripts' / 'annotate_pdf.py'

# Page text as typeset: ligature glyphs as single characters, a real
# end-of-line hyphen, and (last two lines) both problems in one sentence.
LINES = [
    'Our method uses task-speci\ufb01c actions in an interleaved manner.',
    'We introduce ReAct, a novel prompt-',
    'based paradigm to synergize reasoning and acting.',
    'It was a signi\ufb01cantly different prompt-',
    'based approach that was \ufb01rst tested in the \ufb02ow.',
]
LINE_Y = [100, 130, 145, 175, 190]


def new_page():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_font(fontname='F0', fontbuffer=fitz.Font('cjk').buffer)
    for text, y in zip(LINES, LINE_Y):
        page.insert_text((72, y), text, fontname='F0', fontsize=11)
    return doc, page


def make_pdf(path):
    doc, _ = new_page()
    doc.save(path)
    doc.close()


def run_plan(phrase, limit=1):
    """Annotate a fresh copy of the fixture; return (count printed, stderr, annots)."""
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / 'paper.pdf'
        plan = Path(tmp) / 'plan.json'
        make_pdf(pdf)
        plan.write_text(json.dumps([{'page': 1, 'phrase': phrase, 'note': 'n', 'limit': limit}]),
                        encoding='utf-8')
        r = subprocess.run([sys.executable, '-I', str(SCRIPT), str(pdf), str(plan)],
                           capture_output=True, text=True, encoding='utf-8')
        assert r.returncode == 0, r.stderr
        doc = fitz.open(pdf)
        try:
            page = doc[0]  # annotations are only valid while their page object is alive
            highlights = [a for a in page.annots() if a.type[0] == fitz.PDF_ANNOT_HIGHLIGHT]
            quads = [fitz.Quad(a.vertices[i:i + 4]).rect for a in highlights
                     for i in range(0, len(a.vertices), 4)]
        finally:
            doc.close()  # Windows cannot delete the temp dir while the file is open
        return int(r.stdout.strip()), r.stderr, len(highlights), quads


def literal_rects(fragment):
    """Where a fragment sits on the fixture page, found without any of the script's logic."""
    doc, page = new_page()
    flags = fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_PRESERVE_WHITESPACE
    rects = page.search_for(fragment, flags=flags)
    doc.close()
    assert rects, f'fixture does not contain {fragment!r}'
    return rects


def assert_quads_match(quads, expected):
    assert len(quads) == len(expected), f'{len(quads)} quads, expected {len(expected)}'
    for got, want in zip(quads, expected):
        for g, w in zip(tuple(got), tuple(want)):
            assert abs(g - w) <= 1.0, f'highlight {tuple(got)} is off the text {tuple(want)}'


def test_plain_phrase_still_matches():
    count, err, n_highlights, quads = run_plan('We introduce ReAct')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert_quads_match(quads, literal_rects('We introduce ReAct'))


def test_ligature_phrase_written_as_plain_letters():
    count, err, _, quads = run_plan('uses task-specific actions in an interleaved manner')
    assert count == 1, err
    assert_quads_match(quads, literal_rects('uses task-speci\ufb01c actions in an interleaved manner'))


def test_ligature_phrase_written_as_ligature_character():
    count, err, _, _ = run_plan('uses task-speci\ufb01c actions')
    assert count == 1, err


def test_hyphenated_compound_across_line_break():
    # 'prompt-based' as a writer spells it; the page shows 'prompt-' / 'based'.
    count, err, n_highlights, quads = run_plan('a novel prompt-based paradigm to synergize')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert_quads_match(quads, [
        *literal_rects('a novel prompt-'),
        *literal_rects('based paradigm to synergize'),
    ])


def test_other_spellings_of_the_line_break_still_match():
    for phrase in ('a novel prompt- based paradigm',   # whitespace kept after the hyphen
                   'a novel prompt-\nbased paradigm',  # copied straight from extracted text
                   'a novel promptbased paradigm'):    # hyphen dropped
        count, err, _, _ = run_plan(phrase)
        assert count == 1, (phrase, err)


def test_ligature_and_line_break_in_one_phrase():
    count, err, _, quads = run_plan('a significantly different prompt-based approach that was first tested in the flow')
    assert count == 1, err
    assert_quads_match(quads, [
        *literal_rects('a signi\ufb01cantly different prompt-'),
        *literal_rects('based approach that was \ufb01rst tested in the \ufb02ow'),
    ])


def run_custom_plan(build_fn, phrase, limit=1):
    """Annotate a custom fixture PDF; return (count printed, stderr, highlights, texts)."""
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / 'paper.pdf'
        plan = Path(tmp) / 'plan.json'
        doc = fitz.open()
        build_fn(doc)
        doc.save(pdf)
        doc.close()
        plan.write_text(json.dumps([{'page': 1, 'phrase': phrase, 'note': 'n', 'limit': limit}], ensure_ascii=False),
                        encoding='utf-8')
        r = subprocess.run([sys.executable, '-I', str(SCRIPT), str(pdf), str(plan)],
                           capture_output=True, text=True, encoding='utf-8')
        assert r.returncode == 0, r.stderr
        doc = fitz.open(pdf)
        try:
            page = doc[0]
            highlights = [a for a in page.annots() if a.type[0] == fitz.PDF_ANNOT_HIGHLIGHT]
            quads = [fitz.Quad(a.vertices[i:i + 4]).rect for a in highlights
                     for i in range(0, len(a.vertices), 4)]
            texts = [' '.join(page.get_textbox(q).split()) for q in quads]
        finally:
            doc.close()
        return int(r.stdout.strip()), r.stderr, len(highlights), quads, texts


def test_same_line_font_switch_is_not_truncated():
    def build(doc):
        p = doc.new_page()
        p.insert_text((72, 100), 'Our method ', fontname='tiro', fontsize=11)
        p.insert_text((130, 100), 'ReAct', fontname='cour', fontsize=11)
        p.insert_text((170, 100), ' outperforms CoT on benchmarks.', fontname='tiro', fontsize=11)

    count, err, n_highlights, _, texts = run_custom_plan(build, 'Our method ReAct outperforms CoT on benchmarks.')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert err == '', err
    joined = ' '.join(texts)
    for token in ('Our method', 'ReAct', 'outperforms CoT on benchmarks.'):
        assert token in joined, texts


def test_cross_column_wrap_is_one_highlight():
    def build(doc):
        p = doc.new_page(width=612, height=792)
        p.insert_text((72, 720), 'We show that interleaved reasoning and', fontsize=11)
        p.insert_text((320, 72), 'acting improves decision accuracy significantly.', fontsize=11)

    count, err, n_highlights, quads, texts = run_custom_plan(
        build, 'We show that interleaved reasoning and acting improves decision accuracy'
    )
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert len(quads) == 2, quads
    assert err == '', err
    joined = ' '.join(texts)
    assert 'interleaved reasoning and' in joined and 'acting improves decision accuracy' in joined, texts


def test_curly_quotes_match_straight_quotes():
    def build(doc):
        p = doc.new_page()
        p.insert_font(fontname='F0', fontbuffer=fitz.Font('cjk').buffer)
        p.insert_text((72, 100), 'This synergy between \u201cacting\u201d and \u2018reasoning\u2019 works.', fontname='F0', fontsize=11)

    count, err, n_highlights, _, _ = run_custom_plan(build, 'This synergy between "acting" and \'reasoning\' works.')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert err == '', err


def test_endash_emdash_and_minus_match_ascii_hyphen():
    def build(doc):
        p = doc.new_page()
        p.insert_font(fontname='F0', fontbuffer=fitz.Font('helv').buffer)
        p.insert_text((72, 100), 'Success improves by 10\u201334% in A\u2014B with \u22120.5 loss.', fontname='F0', fontsize=11)

    count, err, n_highlights, _, _ = run_custom_plan(build, 'Success improves by 10-34% in A-B with -0.5 loss.')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert err == '', err


def test_cjk_wrapped_across_lines_matches():
    def build(doc):
        p = doc.new_page()
        p.insert_font(fontname='F0', fontbuffer=fitz.Font('cjk').buffer)
        p.insert_text((72, 100), '本文提出一种将推理轨迹与任务动作', fontname='F0', fontsize=11)
        p.insert_text((72, 118), '交替结合的新型提示框架。', fontname='F0', fontsize=11)

    count, err, n_highlights, quads, texts = run_custom_plan(
        build, '本文提出一种将推理轨迹与任务动作交替结合的新型提示框架。'
    )
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert len(quads) == 2, quads
    assert err == '', err
    assert '本文提出一种将推理轨迹与任务动作' in ''.join(texts) and '交替结合的新型提示框架。' in ''.join(texts), texts


def test_hyphen_fidelity_protects_signs_ranges_and_prefers_exact():
    # 1) Page only has positive 0.12 -> searching -0.12 must NOT match.
    def build_pos_only(doc):
        p = doc.new_page()
        p.insert_text((72, 100), 'The effect was 0.12 overall.', fontsize=11)

    count, err, n_highlights, _, _ = run_custom_plan(build_pos_only, 'effect was \u22120.12')
    assert (count, n_highlights) == (0, 0), (count, n_highlights, err)
    assert '[warn] no match' in err, err

    # 2) Page has 0.12 first, then -0.12 -> must highlight -0.12 only (no ambiguous warn).
    def build_pos_and_neg(doc):
        p = doc.new_page()
        p.insert_font(fontname='F0', fontbuffer=fitz.Font('helv').buffer)
        p.insert_text((72, 100), 'First effect was 0.12 here.', fontname='F0', fontsize=11)
        p.insert_text((72, 120), 'Second effect was \u22120.12 here.', fontname='F0', fontsize=11)

    count, err, n_highlights, _, texts = run_custom_plan(build_pos_and_neg, 'effect was \u22120.12')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert err == '', err
    assert '\u22120.12' in ' '.join(texts) or '-0.12' in ' '.join(texts), texts

    # 3) Page has '15 people' before '1–5 people' -> must highlight '1–5 people'.
    def build_range(doc):
        p = doc.new_page()
        p.insert_font(fontname='F0', fontbuffer=fitz.Font('helv').buffer)
        p.insert_text((72, 100), 'We interviewed 15 people in phase one.', fontname='F0', fontsize=11)
        p.insert_text((72, 120), 'Each group had 1\u20135 people in phase two.', fontname='F0', fontsize=11)

    count, err, n_highlights, _, texts = run_custom_plan(build_range, '1\u20135 people')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert err == '', err
    assert '1\u20135' in ' '.join(texts), texts

    # 4) Page has 'pretraining' before 'pre-training' -> must prefer exact 'pre-training'.
    def build_compound(doc):
        p = doc.new_page()
        p.insert_text((72, 100), 'Standard pretraining uses large corpora.', fontsize=11)
        p.insert_text((72, 120), 'Stage two pre-training improves transfer.', fontsize=11)

    count, err, n_highlights, _, texts = run_custom_plan(build_compound, 'pre-training')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)
    assert err == '', err
    assert 'pre-training' in ' '.join(texts), texts

    # 5) Letter-hyphen-digit ('COVID-19') can still match 'COVID19' when no exact form exists.
    def build_covid(doc):
        p = doc.new_page()
        p.insert_text((72, 100), 'Data collected during COVID19 lockdowns.', fontsize=11)

    count, err, n_highlights, _, _ = run_custom_plan(build_covid, 'COVID-19')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)

    # 6) APA leading-zero-omitted negative ('r = −.32') must NOT match positive 'r = .32'.
    def build_apa_pos(doc):
        p = doc.new_page()
        p.insert_text((72, 100), 'correlation r = .32 here.', fontsize=11)

    count, err, n_highlights, _, _ = run_custom_plan(build_apa_pos, 'r = \u2212.32')
    assert (count, n_highlights) == (0, 0), (count, n_highlights, err)
    assert '[warn] no match' in err, err

    # 7) Fallback dehyphenate() must NOT join numeric range '1- 5 people' into '15 people'.
    def build_range_pos(doc):
        p = doc.new_page()
        p.insert_text((72, 100), 'We had 15 people overall.', fontsize=11)

    count, err, n_highlights, _, _ = run_custom_plan(build_range_pos, '1- 5 people')
    assert (count, n_highlights) == (0, 0), (count, n_highlights, err)
    assert '[warn] no match' in err, err

    # 8) Digit-hyphen-letter ('10-fold') can still match '10fold' when no exact form exists.
    def build_fold(doc):
        p = doc.new_page()
        p.insert_text((72, 100), 'We ran 10fold cross validation.', fontsize=11)

    count, err, n_highlights, _, _ = run_custom_plan(build_fold, '10-fold')
    assert (count, n_highlights) == (1, 1), (count, n_highlights, err)


def test_note_style_both_writes_highlight_and_text_icon():
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / 'paper.pdf'
        plan = Path(tmp) / 'plan.json'
        make_pdf(pdf)
        plan.write_text(json.dumps([{'page': 1, 'phrase': 'We introduce ReAct', 'note': 'n'}]), encoding='utf-8')
        r = subprocess.run([sys.executable, '-I', str(SCRIPT), str(pdf), str(plan), '--note-style', 'both'],
                           capture_output=True, text=True, encoding='utf-8')
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == '2', r.stdout
        doc = fitz.open(pdf)
        try:
            page = doc[0]
            kinds = [a.type[1] for a in page.annots()]
        finally:
            doc.close()
        assert kinds.count('Highlight') == 1 and kinds.count('Text') == 1, kinds


def test_group_wrapped_hits_does_not_merge_adjacent_wrapped_occurrences():
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import annotate_pdf
        doc = fitz.open()
        try:
            page = doc.new_page()
            page.insert_text((72, 100), 'see alpha', fontsize=11)
            page.insert_text((72, 118), 'beta alpha', fontsize=11)
            page.insert_text((72, 136), 'beta end', fontsize=11)
            hits = page.search_for('alpha beta', quads=True)
            groups = annotate_pdf.group_wrapped_hits(hits, page, 'alpha beta')
            assert [len(g) for g in groups] == [2, 2], [len(g) for g in groups]
        finally:
            doc.close()
    finally:
        sys.path.pop(0)


def test_text_not_on_page_is_still_reported():
    count, err, n_highlights, _ = run_plan('this sentence is nowhere on the page')
    assert (count, n_highlights) == (0, 0)
    assert '[warn] no match on page 1' in err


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
