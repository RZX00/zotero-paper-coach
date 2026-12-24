#!/usr/bin/env python3
"""Import a local PDF into the running Zotero desktop app via the connector API.

Why this exists:
- `open -a Zotero file.pdf` is not a reliable import path on macOS
- Zotero's local connector on 127.0.0.1:23119 is the stable desktop import route
- Local API may be disabled and zotero.sqlite may be locked, so we resolve the imported
  attachment by inspecting the newest matching file under ~/Zotero/storage

Usage:
  python3 import_pdf_to_zotero.py /path/to/file.pdf --title "My Test PDF" --open
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Optional

CONNECTOR_BASE = "http://127.0.0.1:23119"
# Always bypass system HTTP(S)_PROXY settings when talking to the local Zotero connector.
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def ping_connector(timeout: float = 2.0, connector_base: str = CONNECTOR_BASE) -> None:
    req = urllib.request.Request(connector_base.rstrip('/') + '/connector/ping', method='GET')
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        body = resp.read().decode('utf-8', 'replace')
        if resp.status != 200 or 'Zotero is running' not in body:
            raise RuntimeError('Zotero connector ping failed')


def get_selected_collection(timeout: float = 3.0, connector_base: str = CONNECTOR_BASE) -> dict:
    req = urllib.request.Request(
        connector_base.rstrip('/') + '/connector/getSelectedCollection',
        method='POST',
        data=b'{}',
        headers={'Content-Type': 'application/json'},
    )
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8', 'replace'))


def _read_error_body(err: urllib.error.HTTPError) -> str:
    try:
        return err.read().decode('utf-8', 'replace')
    except Exception as read_err:
        return f'{err} (error body unreadable: {read_err})'


def import_pdf(
    pdf_path: pathlib.Path,
    title: str,
    timeout: float = 120.0,
    connector_base: str = CONNECTOR_BASE,
    session_id: Optional[str] = None,
    data: Optional[bytes] = None,
) -> dict:
    session_id = session_id or ('paper-coach-' + uuid.uuid4().hex)
    meta = {
        'sessionID': session_id,
        'url': pdf_path.as_uri(),
        'title': title,
    }
    if data is None:
        data = pdf_path.read_bytes()
    req = urllib.request.Request(
        connector_base.rstrip('/') + '/connector/saveStandaloneAttachment',
        method='POST',
        data=data,
        headers={
            'Content-Type': 'application/pdf',
            'X-Zotero-Connector-API-Version': '3',
            # Header values are sent as latin-1; ASCII-only JSON keeps CJK titles valid.
            'X-Metadata': json.dumps(meta),
        },
    )
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        body = resp.read().decode('utf-8', 'replace')
        parsed = json.loads(body or '{}')
        return {
            'status': resp.status,
            'sessionID': session_id,
            'response': parsed,
        }


def find_imported_attachment_key(
    source_pdf: pathlib.Path,
    since_ts: float,
    window_seconds: float = 180.0,
    storage_root: Optional[pathlib.Path] = None,
) -> Optional[str]:
    storage_root = storage_root or (pathlib.Path.home() / 'Zotero' / 'storage')
    if not storage_root.exists():
        return None

    source_size = source_pdf.stat().st_size
    source_hash = sha256_file(source_pdf)
    candidates = []
    cutoff = since_ts - 5
    now = time.time()

    for pdf in storage_root.glob('*/*.pdf'):
        try:
            st = pdf.stat()
        except FileNotFoundError:
            continue
        if st.st_mtime < cutoff or (now - st.st_mtime) > window_seconds:
            continue
        if st.st_size != source_size:
            continue
        candidates.append((st.st_mtime, pdf))

    candidates.sort(reverse=True)

    for _, pdf in candidates:
        try:
            if sha256_file(pdf) == source_hash:
                return pdf.parent.name
        except Exception:
            continue
    return None


def wait_for_imported_attachment_key(
    source_pdf: pathlib.Path,
    since_ts: float,
    storage_root: pathlib.Path,
    timeout: float = 5.0,
    interval: float = 0.25,
) -> Optional[str]:
    deadline = time.monotonic() + max(timeout, 0.0)
    while True:
        key = find_imported_attachment_key(source_pdf, since_ts, storage_root=storage_root)
        if key:
            return key
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(interval, remaining))


def open_in_zotero(item_key: str) -> None:
    uri = f'zotero://open-pdf/library/items/{item_key}'
    if sys.platform == 'darwin':
        subprocess.run(['open', uri], check=True)
    elif sys.platform == 'win32':
        os.startfile(uri)
    else:
        subprocess.run(['xdg-open', uri], check=True)


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('--title', help='Attachment title to show in Zotero')
    ap.add_argument('--open', action='store_true', help='Open the imported PDF in Zotero after import')
    ap.add_argument('--json', action='store_true', help='Print machine-readable JSON result')
    ap.add_argument('--data-dir', help='Zotero data directory (defaults to ~/Zotero)')
    ap.add_argument('--connector-url', help='Override local Zotero connector base URL (defaults to ZOTERO_CONNECTOR_URL or http://127.0.0.1:23119)')
    ap.add_argument('--timeout', type=float, default=120.0, help='HTTP timeout in seconds for the upload request')
    ap.add_argument('--lookup-timeout', type=float, default=5.0, help='How long to poll storage/ for the imported file')
    args = ap.parse_args()

    pdf_path = pathlib.Path(args.pdf).expanduser().resolve()
    if not pdf_path.exists():
        print(f'PDF not found: {pdf_path}', file=sys.stderr)
        return 2
    if pdf_path.suffix.lower() != '.pdf':
        print(f'Not a PDF: {pdf_path}', file=sys.stderr)
        return 2

    connector_base = (args.connector_url or os.environ.get('ZOTERO_CONNECTOR_URL') or CONNECTOR_BASE).rstrip('/')
    data_dir = pathlib.Path(args.data_dir).expanduser().resolve() if args.data_dir else (pathlib.Path.home() / 'Zotero')
    storage_root = data_dir / 'storage'
    title = args.title or pdf_path.stem
    session_id = 'paper-coach-' + uuid.uuid4().hex
    started = time.time()

    # Phase 1: pre-POST probes and local PDF read (safe to retry on failure).
    try:
        pdf_bytes = pdf_path.read_bytes()
        ping_connector(connector_base=connector_base)
        target = get_selected_collection(connector_base=connector_base)
    except urllib.error.HTTPError as e:
        body = _read_error_body(e)
        result = {
            'ok': False,
            'imported': False,
            'status': e.code,
            'error': body,
        }
    except Exception as e:
        result = {
            'ok': False,
            'imported': False,
            'error': str(e),
        }
    else:
        # Phase 2: upload POST. A timeout/reset/5xx/bad response after sending means
        # Zotero may already have imported the attachment.
        try:
            imported = import_pdf(
                pdf_path,
                title,
                timeout=args.timeout,
                connector_base=connector_base,
                session_id=session_id,
                data=pdf_bytes,
            )
        except urllib.error.HTTPError as e:
            body = _read_error_body(e)
            if 400 <= e.code < 500:
                result = {
                    'ok': False,
                    'imported': False,
                    'status': e.code,
                    'sessionID': session_id,
                    'error': body,
                }
            else:
                result = {
                    'ok': False,
                    'imported': 'unknown',
                    'status': e.code,
                    'sessionID': session_id,
                    'error': body,
                    'warning': 'The upload request was sent to Zotero; check Zotero before retrying to avoid duplicate imports.',
                }
        except Exception as e:
            result = {
                'ok': False,
                'imported': 'unknown',
                'sessionID': session_id,
                'error': str(e),
                'warning': 'The upload request was sent to Zotero; check Zotero before retrying to avoid duplicate imports.',
            }
        else:
            # Phase 3: import succeeded; lookup or open failures must not turn ok into False.
            result = {
                'ok': True,
                'imported': True,
                'pdf': str(pdf_path),
                'title': title,
                'libraryName': target.get('libraryName'),
                'targetName': target.get('name'),
                'import': imported,
                'attachmentKey': None,
            }
            try:
                item_key = wait_for_imported_attachment_key(
                    pdf_path, started, storage_root=storage_root, timeout=args.lookup_timeout
                )
                result['attachmentKey'] = item_key
            except Exception as e:
                item_key = None
                result['warning'] = f'Imported, but failed to look up attachment key: {e}'

            if args.open and item_key:
                try:
                    open_in_zotero(item_key)
                    result['opened'] = True
                except (OSError, subprocess.CalledProcessError) as e:
                    result['opened'] = False
                    msg = f'Imported, but could not open it in Zotero: {e}'
                    result['warning'] = f"{result['warning']}; {msg}" if result.get('warning') else msg
            elif args.open:
                result['opened'] = False
                if not result.get('warning'):
                    result['warning'] = 'Imported, but failed to resolve attachment key for immediate open'

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get('ok') else 1
    else:
        if result.get('ok'):
            print(f"Imported into Zotero: {result.get('title')}")
            print(f"Library/Target: {result.get('libraryName')} / {result.get('targetName')}")
            if result.get('attachmentKey'):
                print(f"Attachment key: {result['attachmentKey']}")
                print(f"Open URI: zotero://open-pdf/library/items/{result['attachmentKey']}")
            if result.get('warning'):
                print(f"Warning: {result['warning']}")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
