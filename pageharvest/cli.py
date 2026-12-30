"""Command line for PageHarvest, by Aryanmouli Cherupalli."""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

from .core import SUPPORTED, batch, parse_file, search_folder


def _write(text: str, output) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8")
        print(f"Wrote {output}")
    else:
        print(text, end="" if text.endswith("\n") else "\n")


def _demo(out_dir: str) -> int:
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "brief.html").write_text(
        "<html><head><title>Harbor Brief</title></head><body><h1>Harbor Brief</h1>"
        "<p>Delivery terms are net thirty days.</p><h2>Plan</h2><ul><li>Parse</li><li>Cite</li></ul>"
        "<table><tr><th>Item</th><th>Count</th></tr><tr><td>Pages</td><td>12</td></tr></table></body></html>",
        encoding="utf-8")
    (folder / "numbers.csv").write_text("City,Orders\nGlassboro,42\nAustin,17\n", encoding="utf-8")
    with zipfile.ZipFile(folder / "notes.docx", "w") as zf:
        zf.writestr("word/document.xml",
                    '<?xml version="1.0"?><w:document xmlns:w="urn:x"><w:body>'
                    '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Field Notes</w:t></w:r></w:p>'
                    '<w:p><w:r><w:t>The harbor gate opens at dawn.</w:t></w:r></w:p>'
                    "</w:body></w:document>")
    manifest = batch(folder, folder / "converted")
    print(f"Demo converted {manifest['converted']} files, {manifest['failed']} failed.")
    for entry in manifest["entries"]:
        print(f"  {entry['status']}: {entry['source']}")
    doc = parse_file(folder / "brief.html")
    print("\nSample Markdown:\n")
    print(doc.markdown)
    hits = search_folder(folder, "delivery terms")
    print("Search for delivery terms:", hits[0]["locator"] if hits else "no hit")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="pageharvest", description="Local documents to Markdown and structured JSON.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("parse", help="Convert one document")
    p.add_argument("file")
    p.add_argument("--format", choices=["markdown", "json", "chunks"], default="markdown")
    p.add_argument("--max-chars", type=int, default=4000)
    p.add_argument("-o", "--output")

    p = sub.add_parser("batch", help="Convert a folder")
    p.add_argument("folder")
    p.add_argument("-o", "--output", default="converted")
    p.add_argument("--flat", action="store_true", help="Do not walk subfolders")

    p = sub.add_parser("search", help="Search one file or a folder, with locators")
    p.add_argument("path")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser("inspect", help="Show title, outline, tables and warnings")
    p.add_argument("file")

    sub.add_parser("doctor", help="List supported formats")

    p = sub.add_parser("demo", help="Build sample files and convert them")
    p.add_argument("--output", default="pageharvest_demo")

    args = parser.parse_args(argv)
    try:
        if args.command == "parse":
            doc = parse_file(args.file)
            if args.format == "json":
                _write(doc.to_json(), args.output)
            elif args.format == "chunks":
                _write("\n".join(json.dumps(c, ensure_ascii=False) for c in doc.chunks(args.max_chars)), args.output)
            else:
                _write(doc.markdown, args.output)
            for warning in doc.warnings:
                print(f"Warning: {warning}", file=sys.stderr)
        elif args.command == "batch":
            manifest = batch(args.folder, args.output, recursive=not args.flat)
            print(f"Converted {manifest['converted']}, failed {manifest['failed']}. Manifest: {args.output}/manifest.json")
        elif args.command == "search":
            path = Path(args.path)
            hits = (parse_file(path).search(args.query, args.limit) if path.is_file()
                    else search_folder(path, args.query, args.limit))
            if not hits:
                print("No matches.")
            for hit in hits:
                print(f"[{hit['score']}] {hit.get('source', args.path)} {hit['locator']}: {hit['snippet']}")
        elif args.command == "inspect":
            doc = parse_file(args.file)
            print(f"Title: {doc.title}")
            print(f"Format: {doc.fmt}  Words: {doc.word_count}  Blocks: {len(doc.blocks)}  Tables: {len(doc.tables)}")
            print(f"SHA256: {doc.sha256}")
            for item in doc.outline:
                print("  " * (item["level"] - 1) + f"- {item['text']} ({item['locator']})")
            for warning in doc.warnings:
                print(f"Warning: {warning}")
        elif args.command == "doctor":
            print("Supported formats: " + ", ".join(sorted(SUPPORTED)))
            print("Runs fully offline. Scanned image pages need OCR, which is not bundled.")
        elif args.command == "demo":
            return _demo(args.output)
    except (OSError, ValueError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
