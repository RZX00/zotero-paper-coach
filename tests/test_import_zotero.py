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
                self._send_json(200, {
                    'libraryName': state.get('library_name', 'My Library'),
                    'name': state.get('target_name', 'Inbox'),
                })
                return
            if self.path == '/connector/saveStandaloneAttachment':
                state['requests'].append({
                    'meta_raw': self.headers.get('X-Metadata', ''),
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
                    (dest / 'imported.pdf').write_bytes(body)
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
