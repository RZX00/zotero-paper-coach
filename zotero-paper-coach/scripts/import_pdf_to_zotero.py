#!/usr/bin/env python3
"""Import a local PDF or EPUB into the running Zotero desktop app via the connector API.

Why this exists:
- `open -a Zotero file.pdf` is not a reliable import path on macOS
- Zotero's local connector on 127.0.0.1:23119 is the stable desktop import route
- Local API may be disabled and zotero.sqlite may be locked, so we resolve the imported
  attachment by hashing files under Zotero's storage directory

Usage:
  python3 import_pdf_to_zotero.py /path/to/file.pdf --title "My Paper" --tags "paper-coach 预标注" --open
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Optional

CONNECTOR_BASE = "http://127.0.0.1:23119"
SUPPORTED_TYPES = {
    '.pdf': 'application/pdf',
    '.epub': 'application/epub+zip',
}
# Always bypass system HTTP(S)_PROXY settings when talking to the local Zotero connector.
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def detect_zotero_data_dir(explicit: Optional[str] = None) -> pathlib.Path:
    """Resolve Zotero's data dir: explicit arg > prefs.js dataDir > ~/Zotero."""
    if explicit:
        return pathlib.Path(explicit).expanduser().resolve()

    profile_roots: list[pathlib.Path] = []
    home = pathlib.Path.home()
    if sys.platform == 'win32':
        appdata = os.environ.get('APPDATA')
        if appdata:
            profile_roots.append(pathlib.Path(appdata) / 'Zotero' / 'Zotero' / 'Profiles')
    elif sys.platform == 'darwin':
        profile_roots.append(home / 'Library' / 'Application Support' / 'Zotero' / 'Profiles')
    else:
        profile_roots.append(home / '.zotero' / 'zotero')

    for root in profile_roots:
        if not root.is_dir():
            continue
        for prefs in sorted(root.glob('*/prefs.js')):
            try:
                content = prefs.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            if not re.search(r'user_pref\("extensions\.zotero\.useDataDir",\s*true\);', content):
                continue
            m = re.search(r'user_pref\("extensions\.zotero\.dataDir",\s*"((?:\\.|[^"\\])*)"\);', content)
            if m:
                try:
                    decoded = json.loads(f'"{m.group(1)}"')
                    cand = pathlib.Path(decoded).expanduser()
                    if cand.is_dir():
                        return cand.resolve()
                except Exception:
                    continue

    return (home / 'Zotero').resolve()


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


def resolve_target_id(selected: dict, collection: Optional[str]) -> Optional[str]:
    if not collection:
        return None
    want = collection.strip()
    targets = selected.get('targets') or []
    for t in targets:
        if t.get('id') == want:
            return t.get('id')
    for t in targets:
        if (t.get('name') or '').strip().lower() == want.lower():
            return t.get('id')
    raise ValueError(f'Collection not found in Zotero targets: {collection!r}')


def update_session(
    session_id: str,
    target_id: Optional[str],
    tags: Optional[str],
    connector_base: str = CONNECTOR_BASE,
    timeout: float = 5.0,
) -> dict:
    payload: dict = {'sessionID': session_id}
    if target_id:
        payload['target'] = target_id
    if tags:
        payload['tags'] = tags
    req = urllib.request.Request(
        connector_base.rstrip('/') + '/connector/updateSession',
        method='POST',
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={
            'Content-Type': 'application/json; charset=utf-8',
            'X-Zotero-Connector-API-Version': '3',
        },
    )
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        body = resp.read().decode('utf-8', 'replace')
        return {'status': resp.status, 'response': body}


def _read_error_body(err: urllib.error.HTTPError) -> str:
    try:
        return err.read().decode('utf-8', 'replace')
    except Exception as read_err:
        return f'{err} (error body unreadable: {read_err})'


def import_file(
    file_path: pathlib.Path,
    title: str,
    timeout: float = 120.0,
    connector_base: str = CONNECTOR_BASE,
    session_id: Optional[str] = None,
    data: Optional[bytes] = None,
    content_type: Optional[str] = None,
) -> dict:
    session_id = session_id or ('paper-coach-' + uuid.uuid4().hex)
    ctype = content_type or SUPPORTED_TYPES.get(file_path.suffix.lower(), 'application/pdf')
    meta = {
        'sessionID': session_id,
        'url': file_path.as_uri(),
        'title': title,
    }
    if data is None:
        data = file_path.read_bytes()
    req = urllib.request.Request(
        connector_base.rstrip('/') + '/connector/saveStandaloneAttachment',
        method='POST',
        data=data,
        headers={
            'Content-Type': ctype,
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
            'contentType': ctype,
            'response': parsed,
        }


# Backwards-compatible alias for callers importing import_pdf directly.
import_pdf = import_file


def find_imported_attachment_key(
    source_file: pathlib.Path,
    since_ts: float,
    window_seconds: float = 180.0,
    storage_root: Optional[pathlib.Path] = None,
) -> Optional[str]:
    storage_root = storage_root or (detect_zotero_data_dir() / 'storage')
    if not storage_root.exists():
        return None

    source_size = source_file.stat().st_size
    source_hash = sha256_file(source_file)
    suffix = source_file.suffix.lower()
    glob_pat = f'*/*{suffix}' if suffix in SUPPORTED_TYPES else '*/*.*'
    candidates = []
    cutoff = since_ts - 5
    now = time.time()

    for f in storage_root.glob(glob_pat):
        try:
            st = f.stat()
        except FileNotFoundError:
            continue
        if st.st_mtime < cutoff or (now - st.st_mtime) > window_seconds:
            continue
        if st.st_size != source_size:
            continue
        candidates.append((st.st_mtime, f))

    candidates.sort(reverse=True)

    for _, f in candidates:
        try:
            if sha256_file(f) == source_hash:
                return f.parent.name
        except Exception:
            continue
    return None


def wait_for_imported_attachment_key(
    source_file: pathlib.Path,
    since_ts: float,
    storage_root: pathlib.Path,
    timeout: float = 5.0,
    interval: float = 0.25,
) -> Optional[str]:
    deadline = time.monotonic() + max(timeout, 0.0)
    while True:
        key = find_imported_attachment_key(source_file, since_ts, storage_root=storage_root)
        if key:
            return key
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(interval, remaining))


def resolve_target_library_id(selected: dict, target_id: Optional[str]) -> int:
    """Resolve the Zotero libraryID owning target_id by tracking level-0 L<id> headers."""
    default_lib = selected.get('libraryID')
    fallback = int(default_lib) if isinstance(default_lib, int) and default_lib > 0 else 1
    if not target_id:
        return fallback
    current_lib = fallback
    for t in selected.get('targets') or []:
        tid = str(t.get('id') or '')
        if t.get('level') == 0 and tid.startswith('L') and tid[1:].isdigit():
            current_lib = int(tid[1:])
        if tid == target_id:
            return current_lib
    return fallback


def build_open_uri(item_key: str, library_id: int, suffix: str) -> str:
    if library_id and library_id != 1:
        # Connector getSelectedCollection exposes local libraryID (not groupID),
        # so use Zotero's legacy <libraryID>_<itemKey> URI format for non-personal libraries.
        if suffix == '.pdf':
            return f'zotero://open-pdf/{library_id}_{item_key}/1'
        return f'zotero://select/items/{library_id}_{item_key}'
    action = 'open-pdf' if suffix == '.pdf' else 'select'
    return f'zotero://{action}/library/items/{item_key}'


def open_in_zotero(uri: str) -> None:
    if not uri.startswith('zotero://'):
        uri = f'zotero://open-pdf/library/items/{uri}'
    if sys.platform == 'darwin':
        subprocess.run(['open', uri], check=True)
    elif sys.platform == 'win32':
        os.startfile(uri)
    else:
        subprocess.run(['xdg-open', uri], check=True)


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser(description='Import a local PDF or EPUB into running Zotero via the local connector.')
    ap.add_argument('file', help='Path to a .pdf or .epub file')
    ap.add_argument('--title', help='Attachment title to show in Zotero')
    ap.add_argument('--collection', help='Target collection ID (e.g. C5) or exact name')
    ap.add_argument('--tags', help='Comma-separated tags to attach via updateSession, e.g. "paper-coach 预标注"')
    ap.add_argument('--open', action='store_true', help='Open the imported item in Zotero after import')
    ap.add_argument('--json', action='store_true', help='Print machine-readable JSON result')
    ap.add_argument('--data-dir', help='Zotero data directory (auto-detected from prefs.js or ~/Zotero)')
    ap.add_argument('--connector-url', help='Override local Zotero connector base URL (defaults to ZOTERO_CONNECTOR_URL or http://127.0.0.1:23119)')
    ap.add_argument('--timeout', type=float, default=120.0, help='HTTP timeout in seconds for the upload request')
    ap.add_argument('--lookup-timeout', type=float, default=5.0, help='How long to poll storage/ for the imported file')
    args = ap.parse_args()

    file_path = pathlib.Path(args.file).expanduser().resolve()
    if not file_path.exists():
        print(f'File not found: {file_path}', file=sys.stderr)
        return 2
    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_TYPES:
        print(f'Unsupported file type (expected .pdf or .epub): {file_path}', file=sys.stderr)
        return 2

    connector_base = (args.connector_url or os.environ.get('ZOTERO_CONNECTOR_URL') or CONNECTOR_BASE).rstrip('/')
    data_dir = detect_zotero_data_dir(args.data_dir)
    storage_root = data_dir / 'storage'
    title = args.title or file_path.stem
    session_id = 'paper-coach-' + uuid.uuid4().hex
    started = time.time()

    # Phase 1: pre-POST probes and local file read (safe to retry on failure).
    try:
        file_bytes = file_path.read_bytes()
        ping_connector(connector_base=connector_base)
        target = get_selected_collection(connector_base=connector_base)
        target_id = resolve_target_id(target, args.collection)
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
            imported = import_file(
                file_path,
                title,
                timeout=args.timeout,
                connector_base=connector_base,
                session_id=session_id,
                data=file_bytes,
                content_type=SUPPORTED_TYPES[suffix],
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
            # Phase 3: import succeeded; session updates, lookup, or open failures must not turn ok into False.
            result = {
                'ok': True,
                'imported': True,
                'file': str(file_path),
                'pdf': str(file_path),
                'title': title,
                'contentType': SUPPORTED_TYPES[suffix],
                'libraryName': target.get('libraryName'),
                'targetName': target.get('name'),
                'targetID': target_id,
                'import': imported,
                'attachmentKey': None,
            }
            warnings: list[str] = []

            if target_id or args.tags:
                try:
                    # Zotero's recognizer may asynchronously attach a parent item after upload,
                    # so update twice when applying collection/tags. Keep the selected collection
                    # when only --tags is passed, otherwise saveSession clears collection membership.
                    current_target = f"C{target['id']}" if target.get('id') else f"L{target.get('libraryID', 1)}"
                    fallback_target = target_id or current_target
                    time.sleep(0.5)
                    u1 = update_session(session_id, fallback_target, args.tags, connector_base=connector_base)
                    time.sleep(1.5)
                    u2 = update_session(session_id, fallback_target, args.tags, connector_base=connector_base)
                    result['sessionUpdates'] = [u1, u2]
                except Exception as e:
                    warnings.append(f'Imported, but failed to apply collection/tags via updateSession: {e}')

            try:
                item_key = wait_for_imported_attachment_key(
                    file_path, started, storage_root=storage_root, timeout=args.lookup_timeout
                )
                result['attachmentKey'] = item_key
                if item_key:
                    resolved_library_id = resolve_target_library_id(target, target_id)
                    result['openURI'] = build_open_uri(item_key, resolved_library_id, suffix)
            except Exception as e:
                item_key = None
                warnings.append(f'Imported, but failed to look up attachment key: {e}')

            if args.open and item_key:
                try:
                    open_in_zotero(result['openURI'])
                    result['opened'] = True
                except (OSError, subprocess.CalledProcessError) as e:
                    result['opened'] = False
                    warnings.append(f'Imported, but could not open it in Zotero: {e}')
            elif args.open:
                result['opened'] = False
                warnings.append('Imported, but failed to resolve attachment key for immediate open')

            if warnings:
                result['warning'] = '; '.join(warnings)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get('ok') else 1
    else:
        if result.get('ok'):
            print(f"Imported into Zotero: {result.get('title')}")
            print(f"Library/Target: {result.get('libraryName')} / {result.get('targetName')}")
            if result.get('attachmentKey'):
                print(f"Attachment key: {result['attachmentKey']}")
                print(f"Open URI: {result.get('openURI')}")
            if result.get('warning'):
                print(f"Warning: {result['warning']}")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
