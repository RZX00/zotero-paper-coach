#!/usr/bin/env python3
"""Tests for scripts/import_pdf_to_zotero.py using a local mock Zotero connector.

Run from the repo root (stdlib only; pytest also collects it):

    python tests/test_import_zotero.py
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'zotero-paper-coach' / 'scripts' / 'import_pdf_to_zotero.py'


def start_mock_connector(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == '/connector/ping':
                raw = b'Zotero is running'
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get('Content-Length', '0'))
            body = self.rfile.read(length) if length else b''
            if self.path == '/connector/getSelectedCollection':
                payload = {
                    'libraryID': state.get('library_id', 1),
                    'libraryName': state.get('library_name', 'My Library'),
                    'id': state.get('selected_collection_id', None),
                    'name': state.get('target_name', 'Inbox'),
                    'targets': state.get('targets', [
                        {'id': 'L1', 'name': 'My Library', 'level': 0},
                        {'id': 'C5', 'name': 'Reading List', 'level': 1},
                    ]),
                }
                self._send_json(200, payload)
                return
            if self.path == '/connector/updateSession':
                state.setdefault('session_updates', []).append(json.loads(body.decode('utf-8')))
                self._send_json(200, {})
                return
            if self.path == '/connector/saveStandaloneAttachment':
                state['requests'].append({
                    'meta_raw': self.headers.get('X-Metadata', ''),
                    'content_type': self.headers.get('Content-Type', ''),
                    'body_len': len(body),
                    'body_sha256': hashlib.sha256(body).hexdigest(),
                })
                if state.get('truncated_5xx'):
                    self.send_response(502)
                    self.send_header('Content-Type', 'text/plain')
                    self.send_header('Content-Length', '100')
                    self.end_headers()
                    self.wfile.write(b'short')
                    self.wfile.flush()
                    self.close_connection = True
                    return
                delay = state.get('post_delay', 0.0)
                if delay:
                    time.sleep(delay)
                post_status = state.get('post_status', 201)
                if state.get('write_storage_key') and post_status < 400:
                    dest = state['storage_root'] / state['write_storage_key']
                    dest.mkdir(parents=True, exist_ok=True)
                    ext = state.get('write_storage_ext', '.pdf')
                    (dest / f'imported{ext}').write_bytes(body)
                try:
                    self._send_json(post_status, state.get('post_body', {'canRecognize': True}))
                except OSError:
                    pass
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f'http://127.0.0.1:{port}'


def run_import(pdf_path, *args, env_extra=None):
    env = os.environ.copy()
    env.pop('PYTHONUTF8', None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, '-I', str(SCRIPT), str(pdf_path), *map(str, args)],
        capture_output=True,
        env=env,
    )


def make_fake_pdf(path, payload=b'%PDF-1.4\n%fake test pdf\n%%EOF\n'):
    path.write_bytes(payload)
    return payload


def test_import_non_ascii_title_and_gbk_safe_stdout():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        storage_root = data_dir / 'storage'
        pdf = Path(tmp) / 'paper.pdf'
        make_fake_pdf(pdf)
        state = {
            'requests': [],
            'storage_root': storage_root,
            'write_storage_key': 'ABCD1234',
            'library_name': '我的文库 🧠',
            'target_name': '论文 — 精读',
        }
        server, base_url = start_mock_connector(state)
        try:
            r = run_import(
                pdf,
                '--title', '认知科学 — 导论 🧠',
                '--data-dir', data_dir,
                '--connector-url', base_url,
                '--lookup-timeout', '2',
            )
        finally:
            server.shutdown()
            server.server_close()

        assert r.returncode == 0, r.stderr.decode('utf-8', 'replace')
        out = r.stdout.decode('utf-8')
        assert '认知科学 — 导论 🧠' in out, out
        assert '我的文库 🧠 / 论文 — 精读' in out, out
        assert 'Attachment key: ABCD1234' in out, out
        assert len(state['requests']) == 1
        meta_raw = state['requests'][0]['meta_raw']
        meta_raw.encode('ascii')  # header must stay ASCII-safe JSON
        assert json.loads(meta_raw)['title'] == '认知科学 — 导论 🧠'


def test_import_bypasses_http_proxy():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        pdf = Path(tmp) / 'paper.pdf'
        make_fake_pdf(pdf)
        state = {
            'requests': [],
            'storage_root': data_dir / 'storage',
            'write_storage_key': 'NOPROXY1',
        }
        server, base_url = start_mock_connector(state)
        try:
            r = run_import(
                pdf,
                '--json',
                '--data-dir', data_dir,
                '--connector-url', base_url,
                '--lookup-timeout', '2',
                env_extra={
                    'HTTP_PROXY': 'http://127.0.0.1:1',
                    'HTTPS_PROXY': 'http://127.0.0.1:1',
                    'http_proxy': 'http://127.0.0.1:1',
                    'https_proxy': 'http://127.0.0.1:1',
                },
            )
        finally:
            server.shutdown()
            server.server_close()

        assert r.returncode == 0, r.stderr.decode('utf-8', 'replace')
        data = json.loads(r.stdout.decode('utf-8'))
        assert data['ok'] is True and data['imported'] is True, data
        assert data['attachmentKey'] == 'NOPROXY1', data


def test_import_hash_mismatch_returns_none_not_wrong_key():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        wrong_dir = data_dir / 'storage' / 'WRONGKEY'
        wrong_dir.mkdir(parents=True)
        pdf = Path(tmp) / 'paper.pdf'
        payload = make_fake_pdf(pdf, b'%PDF-1.4\nAAAAAAAA\n%%EOF\n')
        wrong_payload = b'%PDF-1.4\nBBBBBBBB\n%%EOF\n'
        assert len(payload) == len(wrong_payload)
        (wrong_dir / 'other.pdf').write_bytes(wrong_payload)

        state = {'requests': [], 'storage_root': data_dir / 'storage'}
        server, base_url = start_mock_connector(state)
        try:
            r = run_import(
                pdf,
                '--json',
                '--data-dir', data_dir,
                '--connector-url', base_url,
                '--lookup-timeout', '0.5',
            )
        finally:
            server.shutdown()
            server.server_close()

        assert r.returncode == 0, r.stderr.decode('utf-8', 'replace')
        data = json.loads(r.stdout.decode('utf-8'))
        assert data['ok'] is True and data['imported'] is True, data
        assert data['attachmentKey'] is None, data


def test_import_timeout_during_post_reports_imported_unknown():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        pdf = Path(tmp) / 'paper.pdf'
        make_fake_pdf(pdf)
        state = {
            'requests': [],
            'storage_root': data_dir / 'storage',
            'post_delay': 0.8,
        }
        server, base_url = start_mock_connector(state)
        try:
            r = run_import(
                pdf,
                '--json',
                '--data-dir', data_dir,
                '--connector-url', base_url,
                '--timeout', '0.2',
            )
        finally:
            server.shutdown()
            server.server_close()

        assert r.returncode == 1
        data = json.loads(r.stdout.decode('utf-8'))
        assert data['ok'] is False and data['imported'] == 'unknown', data
        assert 'check Zotero before retrying' in data.get('warning', ''), data
        assert data.get('sessionID', '').startswith('paper-coach-'), data


def test_import_5xx_with_truncated_body_still_reports_imported_unknown():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        pdf = Path(tmp) / 'paper.pdf'
        make_fake_pdf(pdf)
        state = {
            'requests': [],
            'storage_root': data_dir / 'storage',
            'truncated_5xx': True,
        }
        server, base_url = start_mock_connector(state)
        try:
            r = run_import(
                pdf,
                '--json',
                '--data-dir', data_dir,
                '--connector-url', base_url,
            )
        finally:
            server.shutdown()
            server.server_close()

        assert r.returncode == 1
        data = json.loads(r.stdout.decode('utf-8'))
        assert data['ok'] is False and data['imported'] == 'unknown', data
        assert data.get('status') == 502, data
        assert 'check Zotero before retrying' in data.get('warning', ''), data


def test_import_epub_with_collection_and_tags():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        epub = Path(tmp) / 'book.epub'
        epub.write_bytes(b'PK\x03\x04fake-epub-content')
        state = {
            'requests': [],
            'storage_root': data_dir / 'storage',
            'write_storage_key': 'EPUBKEY1',
            'write_storage_ext': '.epub',
        }
        server, base_url = start_mock_connector(state)
        try:
            r = run_import(
                epub,
                '--title', 'Test Book',
                '--collection', 'Reading List',
                '--tags', 'paper-coach 预标注',
                '--json',
                '--data-dir', data_dir,
                '--connector-url', base_url,
                '--lookup-timeout', '2',
            )
        finally:
            server.shutdown()
            server.server_close()

        assert r.returncode == 0, r.stderr.decode('utf-8', 'replace')
        data = json.loads(r.stdout.decode('utf-8'))
        assert data['ok'] is True and data['attachmentKey'] == 'EPUBKEY1', data
        assert data['contentType'] == 'application/epub+zip', data
        assert data['openURI'] == 'zotero://select/library/items/EPUBKEY1', data
        assert state['requests'][0]['content_type'] == 'application/epub+zip'
        updates = state.get('session_updates', [])
        assert len(updates) == 2, updates
        assert updates[0]['target'] == 'C5' and updates[0]['tags'] == 'paper-coach 预标注', updates


def test_tags_without_collection_preserves_selected_collection():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        pdf = Path(tmp) / 'paper.pdf'
        make_fake_pdf(pdf)
        state = {
            'requests': [],
            'storage_root': data_dir / 'storage',
            'write_storage_key': 'KEEPCOLL',
            'selected_collection_id': 5,
            'target_name': 'Reading List',
        }
        server, base_url = start_mock_connector(state)
        try:
            r = run_import(
                pdf,
                '--tags', 'paper-coach',
                '--json',
                '--data-dir', data_dir,
                '--connector-url', base_url,
                '--lookup-timeout', '2',
            )
        finally:
            server.shutdown()
            server.server_close()

        assert r.returncode == 0, r.stderr.decode('utf-8', 'replace')
        updates = state.get('session_updates', [])
        assert len(updates) == 2, updates
        assert updates[0]['target'] == 'C5' and updates[0]['tags'] == 'paper-coach', updates


def test_group_library_uses_legacy_uri_and_tracks_target_library():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        pdf = Path(tmp) / 'group.pdf'
        make_fake_pdf(pdf)
        epub = Path(tmp) / 'group.epub'
        epub.write_bytes(b'PK\x03\x04group-epub')
        targets = [
            {'id': 'L1', 'name': 'My Library', 'level': 0},
            {'id': 'C5', 'name': 'Personal', 'level': 1},
            {'id': 'L2', 'name': 'Lab Group', 'level': 0},
            {'id': 'C9', 'name': 'Group Col', 'level': 1},
        ]

        # PDF in group collection selected from personal library default
        state_pdf = {
            'requests': [],
            'storage_root': data_dir / 'storage',
            'write_storage_key': 'GRPPDF01',
            'library_id': 1,
            'targets': targets,
        }
        server, base_url = start_mock_connector(state_pdf)
        try:
            rp = run_import(
                pdf, '--collection', 'Group Col', '--json',
                '--data-dir', data_dir, '--connector-url', base_url, '--lookup-timeout', '2',
            )
        finally:
            server.shutdown()
            server.server_close()
        assert rp.returncode == 0, rp.stderr.decode('utf-8', 'replace')
        dp = json.loads(rp.stdout.decode('utf-8'))
        assert dp['openURI'] == 'zotero://open-pdf/2_GRPPDF01/1', dp

        # EPUB in group library
        state_epub = {
            'requests': [],
            'storage_root': data_dir / 'storage',
            'write_storage_key': 'GRPEPUB1',
            'write_storage_ext': '.epub',
            'library_id': 2,
            'targets': targets,
        }
        server, base_url = start_mock_connector(state_epub)
        try:
            re_ = run_import(
                epub, '--json',
                '--data-dir', data_dir, '--connector-url', base_url, '--lookup-timeout', '2',
            )
        finally:
            server.shutdown()
            server.server_close()
        assert re_.returncode == 0, re_.stderr.decode('utf-8', 'replace')
        de = json.loads(re_.stdout.decode('utf-8'))
        assert de['openURI'] == 'zotero://select/items/2_GRPEPUB1', de


def test_detect_zotero_data_dir_respects_use_data_dir():
    import importlib.util
    from unittest import mock

    spec = importlib.util.spec_from_file_location('import_pdf_to_zotero', SCRIPT)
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


def test_ping_failure_reports_imported_false():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / 'zotero'
        pdf = Path(tmp) / 'paper.pdf'
        make_fake_pdf(pdf)
        # Bind and immediately close to get an unused port.
        import socket
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]

        r = run_import(
            pdf,
            '--json',
            '--data-dir', data_dir,
            '--connector-url', f'http://127.0.0.1:{port}',
        )
        assert r.returncode == 1
        data = json.loads(r.stdout.decode('utf-8'))
        assert data['ok'] is False and data['imported'] is False, data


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
