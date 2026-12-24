#!/usr/bin/env python3
"""Read-only Zotero library locator and annotation extractor (stdlib only).

Copies zotero.sqlite (plus -wal and -shm when present) into a temporary directory,
opens it strictly read-only, and deletes the temporary directory on exit.
NEVER writes to Zotero's database or files.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from typing import Any, Iterator, Optional

COACH_PREFIXES = ('Zotero Paper Coach', 'OpenClaw')

COLOR_MAP: dict[str, tuple[str, str]] = {
    '#ffd400': ('🟡', 'Yellow'),
    '#ffff00': ('🟡', 'Yellow'),
    '#ffeb3b': ('🟡', 'Yellow'),
    '#2ea8e5': ('🔵', 'Blue'),
    '#53b3ff': ('🔵', 'Blue'),
    '#73b8fa': ('🔵', 'Blue'),
    '#ff6666': ('🔴', 'Red'),
    '#ff4f5f': ('🔴', 'Red'),
    '#f794c2': ('🩷', 'Pink'),
    '#5fb236': ('🟢', 'Green'),
    '#abe699': ('🟢', 'Green'),
    '#a28ae5': ('🟣', 'Purple'),
    '#f19837': ('🟠', 'Orange'),
    '#ffbf54': ('🟠', 'Orange'),
    '#e56eee': ('🩷', 'Magenta'),
    '#aaaaaa': ('⚪', 'Gray'),
}

ANNOTATION_TYPES: dict[int, str] = {
    1: 'highlight',
    2: 'note',
    3: 'image',
    4: 'ink',
    5: 'underline',
}


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def detect_zotero_data_dir(explicit: Optional[str] = None) -> pathlib.Path:
    """Resolve Zotero's data dir: explicit arg > prefs.js dataDir > ~/Zotero."""
    if explicit:
        return pathlib.Path(explicit).expanduser().resolve()

    home = pathlib.Path.home()
    profile_roots: list[pathlib.Path] = []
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


@contextmanager
def open_zotero_readonly(db_path: pathlib.Path) -> Iterator[sqlite3.Connection]:
    if not db_path.is_file():
        raise FileNotFoundError(f'Zotero database not found: {db_path}')
    tmpdir = tempfile.mkdtemp(prefix='zotero_ro_')
    conn: sqlite3.Connection | None = None
    try:
        tmp_db = os.path.join(tmpdir, db_path.name)
        shutil.copy2(db_path, tmp_db)
        for suffix in ('-wal', '-shm'):
            sidecar = pathlib.Path(str(db_path) + suffix)
            if sidecar.is_file():
                shutil.copy2(sidecar, tmp_db + suffix)
        conn = sqlite3.connect(f'file:{tmp_db}?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
        yield conn
    finally:
        if conn is not None:
            conn.close()
        shutil.rmtree(tmpdir, ignore_errors=True)


def _color_info(hex_color: str | None) -> tuple[str, str]:
    if not hex_color:
        return ('⬜', 'Unknown')
    return COLOR_MAP.get(hex_color.strip().lower(), ('⬜', hex_color))


def _resolve_attachment_path(data_dir: pathlib.Path, att_key: str, raw_path: str) -> str:
    if not raw_path:
        return ''
    if raw_path.startswith('storage:'):
        fname = raw_path[len('storage:'):]
        cand = data_dir / 'storage' / att_key / fname
        return str(cand) if cand.exists() else ''
    cand = pathlib.Path(raw_path)
    return str(cand) if cand.exists() else ''


def _field_id_map(cur: sqlite3.Cursor) -> dict[str, int]:
    return {r['fieldName']: r['fieldID'] for r in cur.execute('SELECT fieldID, fieldName FROM fields')}


def _item_fields(cur: sqlite3.Cursor, item_id: int) -> dict[str, str]:
    rows = cur.execute(
        """
        SELECT f.fieldName, iv.value
        FROM itemData id
        JOIN fields f ON id.fieldID = f.fieldID
        JOIN itemDataValues iv ON id.valueID = iv.valueID
        WHERE id.itemID = ?
        """,
        (item_id,),
    ).fetchall()
    return {r['fieldName']: r['value'] for r in rows}


def _item_creators(cur: sqlite3.Cursor, item_id: int) -> list[str]:
    rows = cur.execute(
        """
        SELECT c.firstName, c.lastName
        FROM itemCreators ic
        JOIN creators c ON ic.creatorID = c.creatorID
        WHERE ic.itemID = ?
        ORDER BY ic.orderIndex
        """,
        (item_id,),
    ).fetchall()
    out: list[str] = []
    for r in rows:
        name = f"{(r['firstName'] or '').strip()} {(r['lastName'] or '').strip()}".strip()
        if name:
            out.append(name)
    return out


def _item_attachments(cur: sqlite3.Cursor, item_id: int, item_key: str, item_type: str, data_dir: pathlib.Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if item_type == 'attachment':
        arow = cur.execute(
            'SELECT itemID, contentType, path FROM itemAttachments WHERE itemID = ?',
            (item_id,),
        ).fetchone()
        raw_path = arow['path'] if arow and arow['path'] else ''
        out.append({
            'itemID': item_id,
            'key': item_key,
            'contentType': arow['contentType'] if arow and arow['contentType'] else '',
            'path': raw_path,
            'localPath': _resolve_attachment_path(data_dir, item_key, raw_path),
        })
        return out

    rows = cur.execute(
        """
        SELECT i.itemID, i.key, att.contentType, att.path
        FROM itemAttachments att
        JOIN items i ON att.itemID = i.itemID
        LEFT JOIN deletedItems di ON i.itemID = di.itemID
        WHERE di.itemID IS NULL AND att.parentItemID = ?
        ORDER BY i.itemID
        """,
        (item_id,),
    ).fetchall()
    for r in rows:
        raw_path = r['path'] or ''
        out.append({
            'itemID': r['itemID'],
            'key': r['key'],
            'contentType': r['contentType'] or '',
            'path': raw_path,
            'localPath': _resolve_attachment_path(data_dir, r['key'], raw_path),
        })
    return out


def _annotation_count(cur: sqlite3.Cursor, item_id: int) -> int:
    return cur.execute(
        """
        SELECT COUNT(*)
        FROM itemAnnotations ia
        JOIN items i ON ia.itemID = i.itemID
        LEFT JOIN deletedItems di ON i.itemID = di.itemID
        WHERE di.itemID IS NULL
          AND (
              ia.parentItemID = ?
              OR ia.parentItemID IN (
                  SELECT att.itemID
                  FROM itemAttachments att
                  LEFT JOIN deletedItems da ON att.itemID = da.itemID
                  WHERE da.itemID IS NULL AND att.parentItemID = ?
              )
          )
        """,
        (item_id, item_id),
    ).fetchone()[0]


def list_items(
    conn: sqlite3.Connection,
    data_dir: pathlib.Path,
    limit: int = 15,
    search: str | None = None,
) -> list[dict[str, Any]]:
    cur = conn.cursor()
    title_fid = _field_id_map(cur).get('title')
    params: list[Any] = [title_fid]
    where_extra = ''
    if search:
        where_extra = """
          AND (
              LOWER(COALESCE(iv.value, '')) LIKE ?
              OR EXISTS (
                  SELECT 1
                  FROM itemAttachments att2
                  LEFT JOIN itemData id2 ON att2.itemID = id2.itemID AND id2.fieldID = ?
                  LEFT JOIN itemDataValues iv2 ON id2.valueID = iv2.valueID
                  WHERE att2.parentItemID = i.itemID
                    AND LOWER(COALESCE(iv2.value, '')) LIKE ?
              )
          )
        """
        like = f'%{search.lower()}%'
        params.extend([like, title_fid, like])
    params.append(limit)
    rows = cur.execute(
        f"""
        SELECT i.itemID, i.key, it.typeName, i.dateAdded, COALESCE(iv.value, '') AS title
        FROM items i
        JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
        LEFT JOIN deletedItems di ON i.itemID = di.itemID
        LEFT JOIN itemData id ON i.itemID = id.itemID AND id.fieldID = ?
        LEFT JOIN itemDataValues iv ON id.valueID = iv.valueID
        WHERE di.itemID IS NULL
          AND it.typeName NOT IN ('note', 'annotation')
          AND NOT EXISTS (
              SELECT 1 FROM itemAttachments att_sub
              WHERE att_sub.itemID = i.itemID AND att_sub.parentItemID IS NOT NULL
          )
          {where_extra}
        ORDER BY i.itemID DESC
        LIMIT ?
        """,
        params,
    ).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        atts = _item_attachments(cur, r['itemID'], r['key'], r['typeName'], data_dir)
        out.append({
            'itemID': r['itemID'],
            'key': r['key'],
            'type': r['typeName'],
            'title': r['title'] or '(untitled)',
            'dateAdded': r['dateAdded'],
            'annotations': _annotation_count(cur, r['itemID']),
            'attachments': atts,
        })
    return out


def _group_id_map(cur: sqlite3.Cursor) -> dict[int, int]:
    has_groups = cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='groups'"
    ).fetchone()
    if not has_groups:
        return {}
    cols = {r[1] for r in cur.execute('PRAGMA table_info(groups)').fetchall()}
    if 'libraryID' not in cols or 'groupID' not in cols:
        return {}
    return {
        int(r['libraryID']): int(r['groupID'])
        for r in cur.execute('SELECT libraryID, groupID FROM groups').fetchall()
    }


def _library_scope(library_id: int | None, group_map: dict[int, int]) -> str:
    if library_id is not None and library_id in group_map:
        return f'groups/{group_map[library_id]}'
    return 'library'


def _find_item_row(cur: sqlite3.Cursor, ref: str) -> sqlite3.Row | None:
    if ref.isdigit():
        return cur.execute(
            """
            SELECT i.itemID, i.key, i.libraryID, it.typeName, i.dateAdded
            FROM items i
            JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
            WHERE i.itemID = ?
            """,
            (int(ref),),
        ).fetchone()
    return cur.execute(
        """
        SELECT i.itemID, i.key, i.libraryID, it.typeName, i.dateAdded
        FROM items i
        JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
        WHERE UPPER(i.key) = UPPER(?)
        """,
        (ref.strip(),),
    ).fetchone()


def extract_annotations(
    conn: sqlite3.Connection,
    data_dir: pathlib.Path,
    ref: str,
    user_only: bool = False,
    coach_only: bool = False,
) -> dict[str, Any]:
    cur = conn.cursor()
    row = _find_item_row(cur, ref)
    if row is None:
        raise ValueError(f'Item not found: {ref}')

    target_id = row['itemID']
    target_key = row['key']
    target_type = row['typeName']
    group_map = _group_id_map(cur)
    scope = _library_scope(row['libraryID'] if 'libraryID' in row.keys() else None, group_map)
    fields = _item_fields(cur, target_id)
    creators = _item_creators(cur, target_id)
    attachments = _item_attachments(cur, target_id, target_key, target_type, data_dir)
    att_map = {a['itemID']: a for a in attachments}

    parent_ids = list(att_map.keys())
    if target_id not in parent_ids:
        parent_ids.append(target_id)
    placeholders = ','.join('?' for _ in parent_ids)

    cols = {r[1] for r in cur.execute('PRAGMA table_info(itemAnnotations)').fetchall()}
    has_is_external = 'isExternal' in cols
    has_author_name = 'authorName' in cols
    ext_expr = 'ia.isExternal' if has_is_external else '0 AS isExternal'
    author_expr = 'ia.authorName' if has_author_name else "'' AS authorName"

    ann_rows = cur.execute(
        f"""
        SELECT ia.itemID, ia.parentItemID, ia.type, {author_expr}, {ext_expr},
               ia.text, ia.comment, ia.color, ia.pageLabel, ia.sortIndex,
               i.key AS annKey, i.dateAdded
        FROM itemAnnotations ia
        JOIN items i ON ia.itemID = i.itemID
        LEFT JOIN deletedItems di ON i.itemID = di.itemID
        WHERE di.itemID IS NULL AND ia.parentItemID IN ({placeholders})
        ORDER BY ia.sortIndex ASC, ia.itemID ASC
        """,
        parent_ids,
    ).fetchall()

    annotations: list[dict[str, Any]] = []
    for r in ann_rows:
        author = (r['authorName'] or '').strip()
        is_external = bool(r['isExternal'])
        is_coach = author.startswith(COACH_PREFIXES)
        if user_only and is_coach:
            continue
        if coach_only and not is_coach:
            continue

        att = att_map.get(r['parentItemID'])
        att_key = att['key'] if att else target_key
        ctype = (att['contentType'] if att else '').lower()
        ann_key = r['annKey']
        if 'pdf' in ctype:
            # ?annotation=<key> jumps accurately even when journal pageLabel differs from physical page index.
            deep_link = f'zotero://open-pdf/{scope}/items/{att_key}?annotation={ann_key}'
        else:
            deep_link = f'zotero://select/{scope}/items/{att_key}'

        emoji, cname = _color_info(r['color'])
        annotations.append({
            'itemID': r['itemID'],
            'key': ann_key,
            'type': ANNOTATION_TYPES.get(r['type'], str(r['type'])),
            'authorName': author,
            'isExternal': is_external,
            'isCoach': is_coach,
            'colorHex': r['color'] or '',
            'colorName': cname,
            'colorEmoji': emoji,
            'pageLabel': (r['pageLabel'] or '').strip(),
            'text': (r['text'] or '').strip(),
            'comment': (r['comment'] or '').strip(),
            'dateAdded': r['dateAdded'],
            'deepLink': deep_link,
            'attachmentKey': att_key,
            'contentType': ctype,
        })

    return {
        'itemID': target_id,
        'key': target_key,
        'type': target_type,
        'title': fields.get('title') or '(untitled)',
        'creators': creators,
        'date': fields.get('date') or row['dateAdded'],
        'url': fields.get('url') or '',
        'selectLink': f'zotero://select/{scope}/items/{target_key}',
        'attachments': attachments,
        'annotationCount': len(annotations),
        'annotations': annotations,
    }


def _format_items_md(items: list[dict[str, Any]], heading: str) -> str:
    lines = [f'## {heading}', '']
    if not items:
        lines.append('_No matching items found._')
        return '\n'.join(lines)
    lines.append('| ID | Key | Type | Title | Files | Annotations | Date Added |')
    lines.append('|---:|---|---|---|---:|---:|---|')
    for it in items:
        title = it['title'].replace('|', '\\|')
        fcount = sum(1 for a in it.get('attachments', []) if a.get('localPath'))
        lines.append(
            f"| {it['itemID']} | `{it['key']}` | {it['type']} | {title} | {fcount} | {it['annotations']} | {it['dateAdded'][:10]} |"
        )
    return '\n'.join(lines)


def _format_annotations_md(data: dict[str, Any]) -> str:
    lines = [f"# {data['title']}", '']
    meta: list[str] = []
    if data['creators']:
        meta.append(f"**Authors**: {', '.join(data['creators'])}")
    if data['date']:
        meta.append(f"**Date**: {data['date']}")
    if data['url']:
        meta.append(f"**URL**: {data['url']}")
    meta.append(f"**Zotero**: [{data['key']}]({data['selectLink']})")
    meta.append(f"**Annotations**: {data['annotationCount']}")
    lines.extend(f'- {m}' for m in meta)
    lines.append('')
    if not data['annotations']:
        lines.append('_No matching annotations._')
        return '\n'.join(lines)
    lines.append('## Highlights & Notes')
    lines.append('')
    for idx, ann in enumerate(data['annotations'], 1):
        loc = f"p.{ann['pageLabel']}" if ann['pageLabel'] else 'open'
        tag = ' [coach]' if ann['isCoach'] else ''
        lines.append(
            f"### {idx}. {ann['colorEmoji']} {ann['colorName']} (`{ann['type']}`){tag} — [{loc}]({ann['deepLink']})"
        )
        if ann['text']:
            for line in ann['text'].splitlines():
                lines.append(f'> {line}')
        if ann['comment']:
            lines.append('')
            lines.append(f"**Note**: {ann['comment']}")
        lines.append('')
    return '\n'.join(lines)


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser(description='Read-only Zotero item locator and annotation extractor.')
    ap.add_argument('--data-dir', help='Zotero data directory (auto-detected from prefs.js or ~/Zotero)')
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--recent', nargs='?', const=15, type=int, metavar='N', help='List N recent items')
    group.add_argument('--search', metavar='QUERY', help='Search items by title')
    group.add_argument('--locate', metavar='KEY_OR_QUERY', help='Locate local attachment path(s) by item key, ID, or title query')
    group.add_argument('--annotations', '--item', dest='annotations', metavar='KEY_OR_ID', help='Extract annotations for an item key or itemID')
    ap.add_argument('--user-only', action='store_true', help='Exclude coach-authored annotations')
    ap.add_argument('--coach-only', action='store_true', help='Include only coach-authored annotations')
    ap.add_argument('--limit', type=int, default=20, help='Result limit for --search / --locate')
    ap.add_argument('--json', action='store_true', help='Output JSON instead of Markdown')
    args = ap.parse_args()

    if args.user_only and args.coach_only:
        print('[error] --user-only and --coach-only are mutually exclusive', file=sys.stderr)
        return 2

    data_dir = detect_zotero_data_dir(args.data_dir)
    db_path = data_dir / 'zotero.sqlite'
    try:
        with open_zotero_readonly(db_path) as conn:
            if args.recent is not None:
                items = list_items(conn, data_dir, limit=args.recent)
                print(json.dumps(items, ensure_ascii=False, indent=2) if args.json else _format_items_md(items, f'Recent {len(items)} Zotero Items'))
            elif args.search is not None:
                items = list_items(conn, data_dir, limit=args.limit, search=args.search)
                print(json.dumps(items, ensure_ascii=False, indent=2) if args.json else _format_items_md(items, f'Search: {args.search}'))
            elif args.locate is not None:
                cur = conn.cursor()
                row = _find_item_row(cur, args.locate)
                if row is not None:
                    fields = _item_fields(cur, row['itemID'])
                    items = [{
                        'itemID': row['itemID'],
                        'key': row['key'],
                        'type': row['typeName'],
                        'title': fields.get('title') or '(untitled)',
                        'dateAdded': row['dateAdded'],
                        'annotations': _annotation_count(cur, row['itemID']),
                        'attachments': _item_attachments(cur, row['itemID'], row['key'], row['typeName'], data_dir),
                    }]
                else:
                    items = list_items(conn, data_dir, limit=args.limit, search=args.locate)
                if args.json:
                    print(json.dumps(items, ensure_ascii=False, indent=2))
                else:
                    lines = [f'## Locate: {args.locate}', '']
                    if not items:
                        lines.append('_No matching items found._')
                    for it in items:
                        lines.append(f"- **{it['title']}** (`{it['key']}`)")
                        for att in it['attachments']:
                            lp = att['localPath'] or '(no local file)'
                            lines.append(f"  - `{att['key']}` [{att['contentType'] or 'unknown'}]: `{lp}`")
                    print('\n'.join(lines))
            else:
                data = extract_annotations(conn, data_dir, args.annotations, user_only=args.user_only, coach_only=args.coach_only)
                print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else _format_annotations_md(data))
    except Exception as e:
        print(f'[error] {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
