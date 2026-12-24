#!/usr/bin/env python3
import argparse
try:
    import pymupdf as fitz  # PyMuPDF 1.24.3+; the old 'fitz' name now warns on import
except ImportError:
    import fitz
import json
import sys


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def main():
    _configure_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('-o', '--output', help='Write JSON to this file (UTF-8) instead of stdout')
    args = ap.parse_args()

    doc = fitz.open(args.pdf)
    out = []
    for i, page in enumerate(doc):
        text = page.get_text('text')
        out.append({
            'page': i + 1,
            'text': text[:12000]
        })
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.output:
        # Writing the file ourselves avoids shell redirection re-encoding the text
        # (Windows PowerShell 5.1 turns `>` output into UTF-16 and mangles CJK).
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(text + '\n')
    else:
        print(text)


if __name__ == '__main__':
    main()
