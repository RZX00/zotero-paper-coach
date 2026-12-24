#!/usr/bin/env python3
"""Tests for scripts/zotero_read.py using a synthetic Zotero SQLite database (stdlib only)."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'zotero-paper-coach' / 'scripts' / 'zotero_read.py'


def make_fixture_zotero(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / 'storage' / 'PDFATT01').mkdir(parents=True)
    (data_dir / 'storage' / 'PDFATT01' / 'paper.pdf').write_bytes(b'%PDF-1.4\n%%EOF\n')
    (data_dir / 'storage' / 'EPUBATT1').mkdir(parents=True)
    (data_dir / 'storage' / 'EPUBATT1' / 'book.epub').write_bytes(b'PK')
    (data_dir / 'storage' / 'GRPPDF01').mkdir(parents=True)
    (data_dir / 'storage' / 'GRPPDF01' / 'group.pdf').write_bytes(b'%PDF-1.4\n%%EOF\n')

    conn = sqlite3.connect(data_dir / 'zotero.sqlite')
    cur = conn.cursor()
    cur.executescript("""
        CREATE TABLE itemTypes (itemTypeID INT PRIMARY KEY, typeName TEXT);
        CREATE TABLE fields (fieldID INT PRIMARY KEY, fieldName TEXT);
        CREATE TABLE groups (groupID INT PRIMARY KEY, libraryID INT);
        CREATE TABLE items (itemID INT PRIMARY KEY, itemTypeID INT, dateAdded TEXT, key TEXT, libraryID INT DEFAULT 1);
        CREATE TABLE deletedItems (itemID INT PRIMARY KEY);
        CREATE TABLE itemDataValues (valueID INT PRIMARY KEY, value TEXT);
        CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT);
        CREATE TABLE creators (creatorID INT PRIMARY KEY, firstName TEXT, lastName TEXT);
        CREATE TABLE itemCreators (itemID INT, creatorID INT, orderIndex INT);
        CREATE TABLE itemAttachments (itemID INT PRIMARY KEY, parentItemID INT, contentType TEXT, path TEXT);
        CREATE TABLE itemAnnotations (
            itemID INT PRIMARY KEY, parentItemID INT, type INT, authorName TEXT,
            text TEXT, comment TEXT, color TEXT, pageLabel TEXT, sortIndex TEXT, isExternal INT
        );
    """)
    cur.executemany('INSERT INTO itemTypes VALUES (?, ?)', [(1, 'journalArticle'), (2, 'book'), (3, 'attachment'), (4, 'annotation')])
    cur.executemany('INSERT INTO fields VALUES (?, ?)', [(1, 'title'), (2, 'date'), (3, 'url')])
    cur.execute('INSERT INTO groups VALUES (?, ?)', (999, 2))
    cur.executemany('INSERT INTO items VALUES (?, ?, ?, ?, ?)', [
        (1, 1, '2026-12-01 10:00:00', 'PAPER001', 1),
        (2, 3, '2026-12-01 10:00:00', 'PDFATT01', 1),
        (3, 4, '2026-12-01 10:05:00', 'ANNUSER1', 1),
        (4, 4, '2026-12-01 10:06:00', 'ANNCOCH1', 1),
        (5, 2, '2026-12-02 10:00:00', 'BOOK0001', 1),
        (6, 3, '2026-12-02 10:00:00', 'EPUBATT1', 1),
        (7, 4, '2026-12-02 10:10:00', 'ANNEPUB1', 1),
        (8, 1, '2026-12-03 10:00:00', 'GRP00001', 2),
        (9, 3, '2026-12-03 10:00:00', 'GRPPDF01', 2),
        (10, 4, '2026-12-03 10:10:00', 'GRPANN01', 2),
    ])
    cur.executemany('INSERT INTO itemDataValues VALUES (?, ?)', [
        (1, 'Cognitive Maps Paper'), (2, 'PMF Handbook'), (3, 'Group Study'),
    ])
    cur.executemany('INSERT INTO itemData VALUES (?, ?, ?)', [(1, 1, 1), (5, 1, 2), (8, 1, 3)])
    cur.executemany('INSERT INTO creators VALUES (?, ?, ?)', [(1, 'Jane', 'Doe')])
    cur.executemany('INSERT INTO itemCreators VALUES (?, ?, ?)', [(1, 1, 0)])
    cur.executemany('INSERT INTO itemAttachments VALUES (?, ?, ?, ?)', [
        (2, 1, 'application/pdf', 'storage:paper.pdf'),
        (6, 5, 'application/epub+zip', 'storage:book.epub'),
        (9, 8, 'application/pdf', 'storage:group.pdf'),
    ])
    cur.executemany('INSERT INTO itemAnnotations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', [
        (3, 2, 1, '', 'User highlight text', 'My question?', '#ffd400', '145', '00001', 0),
        (4, 2, 1, 'Zotero Paper Coach', 'Coach highlight', '[词解] plain explanation', '#abe699', '146', '00002', 1),
        (7, 6, 1, '', 'EPUB highlight', 'Book note', '#f794c2', 'ch2', '00001', 0),
        (10, 9, 1, '', 'Group highlight', 'Group note', '#2ea8e5', '12', '00001', 0),
    ])
    conn.commit()
    conn.close()


def run_read(data_dir: Path, *args):
    env = os.environ.copy()
    env.pop('PYTHONUTF8', None)
    return subprocess.run(
        [sys.executable, '-I', str(SCRIPT), '--data-dir', str(data_dir), *map(str, args)],
        capture_output=True,
        env=env,
    )


def test_locate_recent_search_and_annotation_filters():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        make_fixture_zotero(data_dir)

        r_rec = run_read(data_dir, '--recent', '5', '--json')
        assert r_rec.returncode == 0, r_rec.stderr.decode('utf-8', 'replace')
        recent = json.loads(r_rec.stdout.decode('utf-8'))
        assert [it['key'] for it in recent] == ['GRP00001', 'BOOK0001', 'PAPER001'], recent

        r_loc = run_read(data_dir, '--locate', 'Cognitive Maps', '--json')
        assert r_loc.returncode == 0, r_loc.stderr.decode('utf-8', 'replace')
        located = json.loads(r_loc.stdout.decode('utf-8'))
        assert len(located) == 1 and located[0]['attachments'][0]['localPath'].endswith('paper.pdf'), located

        # All annotations + deep link uses ?annotation=<key> (not journal pageLabel=145!)
        r_all = run_read(data_dir, '--annotations', 'PAPER001', '--json')
        assert r_all.returncode == 0, r_all.stderr.decode('utf-8', 'replace')
        data = json.loads(r_all.stdout.decode('utf-8'))
        assert data['annotationCount'] == 2, data
        assert data['annotations'][0]['deepLink'] == 'zotero://open-pdf/library/items/PDFATT01?annotation=ANNUSER1'
        assert data['annotations'][0]['isCoach'] is False and data['annotations'][0]['isExternal'] is False
        assert data['annotations'][1]['isCoach'] is True and data['annotations'][1]['authorName'] == 'Zotero Paper Coach'

        # User-only / coach-only filters
        r_user = run_read(data_dir, '--annotations', 'PAPER001', '--user-only', '--json')
        assert json.loads(r_user.stdout.decode('utf-8'))['annotationCount'] == 1
        r_coach = run_read(data_dir, '--annotations', 'PAPER001', '--coach-only', '--json')
        assert json.loads(r_coach.stdout.decode('utf-8'))['annotationCount'] == 1

        # Markdown output with emoji must not crash Windows GBK console
        r_md = run_read(data_dir, '--annotations', 'BOOK0001')
        assert r_md.returncode == 0, r_md.stderr.decode('utf-8', 'replace')
        md = r_md.stdout.decode('utf-8')
        assert 'zotero://select/library/items/EPUBATT1' in md and 'Book note' in md, md

        # Group item uses groups/<groupID> URI scope
        r_grp = run_read(data_dir, '--annotations', 'GRP00001', '--json')
        assert r_grp.returncode == 0, r_grp.stderr.decode('utf-8', 'replace')
        grp = json.loads(r_grp.stdout.decode('utf-8'))
        assert grp['selectLink'] == 'zotero://select/groups/999/items/GRP00001', grp
        assert grp['annotations'][0]['deepLink'] == 'zotero://open-pdf/groups/999/items/GRPPDF01?annotation=GRPANN01', grp


def test_detect_zotero_data_dir_respects_use_data_dir():
    import importlib.util
    from unittest import mock

    spec = importlib.util.spec_from_file_location('zotero_read', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        custom = tdir / 'custom_zotero'
        custom.mkdir()
        prof = tdir / 'Zotero' / 'Zotero' / 'Profiles' / 'abc.default'
        prof.mkdir(parents=True)
        prefs = prof / 'prefs.js'
        escaped = json.dumps(str(custom))

        env = {'APPDATA': str(tdir)}
        with mock.patch.object(mod.sys, 'platform', 'win32'), mock.patch.dict(mod.os.environ, env, clear=False):
            prefs.write_text(f'user_pref("extensions.zotero.dataDir", {escaped});\n', encoding='utf-8')
            assert mod.detect_zotero_data_dir() == (Path.home() / 'Zotero').resolve()

            prefs.write_text(
                f'user_pref("extensions.zotero.useDataDir", false);\nuser_pref("extensions.zotero.dataDir", {escaped});\n',
                encoding='utf-8',
            )
            assert mod.detect_zotero_data_dir() == (Path.home() / 'Zotero').resolve()

            prefs.write_text(
                f'user_pref("extensions.zotero.useDataDir", true);\nuser_pref("extensions.zotero.dataDir", {escaped});\n',
                encoding='utf-8',
            )
            assert mod.detect_zotero_data_dir() == custom.resolve()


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
