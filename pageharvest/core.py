"""PageHarvest core: local documents to clean Markdown and structured JSON.

Written by Aryanmouli Cherupalli. Standard library only, no network, no
model download, no API key. Every block keeps a locator so an answer can
cite the page, slide, sheet or section it came from.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

SUPPORTED = {
    ".txt", ".md", ".markdown", ".html", ".htm", ".csv", ".tsv", ".json",
    ".xml", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub",
    ".rtf", ".pdf", ".log",
}


@dataclass
class Block:
    kind: str  # heading, paragraph, list, table, code, quote, image, break
    text: str = ""
    level: int = 0
    locator: str = ""
    rows: list = field(default_factory=list)

    def markdown(self) -> str:
        if self.kind == "heading":
            return "#" * max(1, min(6, self.level or 1)) + " " + self.text
        if self.kind == "list":
            return "\n".join("- " + line for line in self.text.splitlines() if line)
        if self.kind == "quote":
            return "\n".join("> " + line for line in self.text.splitlines())
        if self.kind == "code":
            return "```\n" + self.text.rstrip() + "\n```"
        if self.kind == "table" and self.rows:
            width = max(len(r) for r in self.rows)
            rows = [[str(c).replace("|", "\\|").replace("\n", " ") for c in r] + [""] * (width - len(r)) for r in self.rows]
            head = "| " + " | ".join(rows[0]) + " |"
            sep = "| " + " | ".join("---" for _ in range(width)) + " |"
            body = ["| " + " | ".join(r) + " |" for r in rows[1:]]
            return "\n".join([head, sep] + body)
        if self.kind == "image":
            return "![image](" + (self.text or "image") + ")"
        if self.kind == "break":
            return "\n---\n"
        return self.text

    def to_dict(self, index: int) -> dict:
        data = {"index": index, "kind": self.kind, "locator": self.locator or f"block {index + 1}"}
        if self.kind == "table":
            data["rows"] = self.rows
        else:
            data["text"] = self.text
        if self.kind == "heading":
            data["level"] = self.level
        return data


@dataclass
class Document:
    source: str
    fmt: str
    sha256: str
    size: int
    blocks: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    @property
    def title(self) -> str:
        if self.metadata.get("title"):
            return str(self.metadata["title"])
        for block in self.blocks:
            if block.kind == "heading" and block.text:
                return block.text
        return Path(self.source).stem

    @property
    def markdown(self) -> str:
        parts = [b.markdown() for b in self.blocks if b.markdown().strip()]
        return "\n\n".join(parts).strip() + "\n"

    @property
    def word_count(self) -> int:
        return len(re.findall(r"\S+", self.markdown))

    @property
    def outline(self) -> list:
        return [
            {"level": b.level, "text": b.text, "locator": b.locator or f"block {i + 1}"}
            for i, b in enumerate(self.blocks) if b.kind == "heading"
        ]

    @property
    def tables(self) -> list:
        return [
            {"locator": b.locator or f"block {i + 1}", "rows": b.rows}
            for i, b in enumerate(self.blocks) if b.kind == "table"
        ]

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "format": self.fmt,
            "title": self.title,
            "sha256": self.sha256,
            "size_bytes": self.size,
            "word_count": self.word_count,
            "metadata": self.metadata,
            "warnings": self.warnings,
            "outline": self.outline,
            "tables": self.tables,
            "blocks": [b.to_dict(i) for i, b in enumerate(self.blocks)],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def chunks(self, max_chars: int = 4000) -> list:
        """Split into model sized pieces that keep their heading and locator."""
        if max_chars < 200:
            raise ValueError("max_chars must be at least 200")
        chunks, current, heading, locators = [], [], "", []
        size = 0

        def flush():
            nonlocal current, size, locators
            if current:
                text = "\n\n".join(current)
                chunks.append({
                    "chunk": len(chunks) + 1,
                    "heading": heading,
                    "locators": list(dict.fromkeys(locators)),
                    "chars": len(text),
                    "text": text,
                })
            current, size, locators = [], 0, []

        for i, block in enumerate(self.blocks):
            piece = block.markdown()
            if not piece.strip():
                continue
            if block.kind == "heading" and block.level <= 2 and current and size > max_chars * 0.5:
                flush()
            if block.kind == "heading":
                heading = block.text
            if size + len(piece) > max_chars and current:
                flush()
            # A single oversized block is sliced with its locator kept.
            while len(piece) > max_chars:
                current.append(piece[:max_chars])
                locators.append(block.locator or f"block {i + 1}")
                flush()
                piece = piece[max_chars:]
            current.append(piece)
            locators.append(block.locator or f"block {i + 1}")
            size += len(piece) + 2
        flush()
        return chunks

    def search(self, query: str, limit: int = 10) -> list:
        terms = [t.lower() for t in re.findall(r"[\w']+", query) if len(t) > 1]
        if not terms:
            return []
        hits = []
        for i, block in enumerate(self.blocks):
            text = block.markdown()
            low = text.lower()
            score = sum(low.count(t) for t in terms)
            if query.lower() in low:
                score += 5
            if not score:
                continue
            pos = min((low.find(t) for t in terms if low.find(t) >= 0), default=0)
            start = max(0, pos - 90)
            snippet = re.sub(r"\s+", " ", text[start:pos + 180]).strip()
            hits.append({
                "score": score,
                "locator": block.locator or f"block {i + 1}",
                "kind": block.kind,
                "snippet": ("..." if start else "") + snippet,
            })
        hits.sort(key=lambda h: -h["score"])
        return hits[:limit]


def _clean(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text).strip()


# ---------------------------------------------------------------- text forms

def parse_markdown(text: str, locator: str = "") -> list:
    blocks, para, code, table = [], [], None, []

    def flush_para():
        if para:
            blocks.append(Block("paragraph", _clean(" ".join(para)), locator=locator))
            para.clear()

    def flush_table():
        if table:
            rows = [r for r in table if not all(set(c) <= set("-: ") for c in r)]
            if rows:
                blocks.append(Block("table", locator=locator, rows=rows))
            table.clear()

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            if code is None:
                flush_para(); flush_table(); code = []
            else:
                blocks.append(Block("code", "\n".join(code), locator=locator)); code = None
            continue
        if code is not None:
            code.append(line); continue
        heading = re.match(r"^(#{1,6})\s+(.*)", stripped)
        if heading:
            flush_para(); flush_table()
            blocks.append(Block("heading", _clean(heading.group(2)), len(heading.group(1)), locator))
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            flush_para()
            table.append([_clean(c) for c in stripped.strip("|").split("|")])
            continue
        flush_table()
        if re.match(r"^([-*+]|\d+[.)])\s+", stripped):
            flush_para()
            item = re.sub(r"^([-*+]|\d+[.)])\s+", "", stripped)
            if blocks and blocks[-1].kind == "list" and blocks[-1].locator == locator:
                blocks[-1].text += "\n" + item
            else:
                blocks.append(Block("list", item, locator=locator))
            continue
        if stripped.startswith(">"):
            flush_para()
            blocks.append(Block("quote", _clean(stripped.lstrip("> ")), locator=locator))
            continue
        if not stripped:
            flush_para(); continue
        para.append(stripped)
    flush_para(); flush_table()
    if code:
        blocks.append(Block("code", "\n".join(code), locator=locator))
    return blocks


def parse_plain(text: str, locator: str = "") -> list:
    blocks = []
    for chunk in re.split(r"\n\s*\n", text.strip()):
        lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
        if not lines:
            continue
        if len(lines) == 1 and len(lines[0]) <= 90 and (lines[0].isupper() or lines[0].endswith(":")):
            blocks.append(Block("heading", lines[0].rstrip(":"), 2, locator))
        else:
            blocks.append(Block("paragraph", _clean(" ".join(lines)), locator=locator))
    return blocks


class _HTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.stack, self.buf = [], [], []
        self.title, self.rows, self.row, self.cell = "", None, None, None
        self.skip = 0

    def _flush(self, kind="paragraph", level=0):
        text = _clean(" ".join(self.buf))
        self.buf = []
        if text:
            self.blocks.append(Block(kind, text, level))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        if tag in ("p", "div", "section", "article", "li", "blockquote", "pre") or re.fullmatch(r"h[1-6]", tag):
            self.stack.append(tag)
        if tag == "table":
            self.rows = []
        if tag == "tr" and self.rows is not None:
            self.row = []
        if tag in ("td", "th") and self.row is not None:
            self.cell = []
        if tag == "img" and attrs.get("alt"):
            self.blocks.append(Block("image", attrs.get("src", "image")))
            self.buf.append(attrs["alt"])
        if tag == "br":
            self.buf.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1
            return
        if tag == "title":
            self.title = _clean(" ".join(self.buf)); self.buf = []
        elif re.fullmatch(r"h[1-6]", tag):
            self._flush("heading", int(tag[1]))
        elif tag == "li":
            text = _clean(" ".join(self.buf)); self.buf = []
            if text:
                if self.blocks and self.blocks[-1].kind == "list":
                    self.blocks[-1].text += "\n" + text
                else:
                    self.blocks.append(Block("list", text))
        elif tag == "blockquote":
            self._flush("quote")
        elif tag == "pre":
            self._flush("code")
        elif tag in ("p", "div", "section", "article"):
            if self.cell is None:
                self._flush()
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(_clean(" ".join(self.cell))); self.cell = None
        if tag == "tr" and self.row is not None:
            if any(self.row):
                self.rows.append(self.row)
            self.row = None
        if tag == "table" and self.rows is not None:
            if self.rows:
                self.blocks.append(Block("table", rows=self.rows))
            self.rows = None

    def handle_data(self, data):
        if self.skip:
            return
        if self.cell is not None:
            self.cell.append(data)
        elif data.strip():
            self.buf.append(data.strip())


def parse_html(text: str) -> tuple:
    parser = _HTML()
    parser.feed(text)
    parser._flush()
    meta = {"title": parser.title} if parser.title else {}
    return parser.blocks, meta


def parse_delimited(text: str, delimiter: str) -> list:
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    return [Block("table", rows=rows)] if rows else []


def parse_json(text: str) -> list:
    data = json.loads(text)
    blocks = []

    def walk(value, name, level):
        if isinstance(value, dict):
            blocks.append(Block("heading", name, min(level, 6)))
            scalars = {k: v for k, v in value.items() if not isinstance(v, (dict, list))}
            if scalars:
                blocks.append(Block("table", rows=[["Field", "Value"]] + [[k, str(v)] for k, v in scalars.items()]))
            for key, item in value.items():
                if isinstance(item, (dict, list)):
                    walk(item, str(key), level + 1)
        elif isinstance(value, list):
            blocks.append(Block("heading", name, min(level, 6)))
            if value and all(isinstance(v, dict) for v in value):
                keys = []
                for item in value:
                    for key in item:
                        if key not in keys:
                            keys.append(key)
                blocks.append(Block("table", rows=[keys] + [[str(item.get(k, "")) for k in keys] for item in value]))
            else:
                for i, item in enumerate(value):
                    if isinstance(item, (dict, list)):
                        walk(item, f"{name} {i + 1}", level + 1)
                    else:
                        blocks.append(Block("list", str(item)))
        else:
            blocks.append(Block("paragraph", f"{name}: {value}"))

    walk(data, "Document", 1)
    return blocks


def parse_xml(text: str) -> list:
    root = ET.fromstring(text)
    blocks = [Block("heading", root.tag.split("}")[-1], 1)]

    def walk(node, level):
        text = _clean(node.text or "")
        if text:
            blocks.append(Block("paragraph", text))
        for child in node:
            tag = child.tag.split("}")[-1]
            child_text = _clean(" ".join(child.itertext()))
            if len(child) == 0 and child_text:
                blocks.append(Block("paragraph", f"{tag}: {child_text}"))
            else:
                blocks.append(Block("heading", tag, min(level + 1, 6)))
                walk(child, level + 1)

    walk(root, 1)
    return blocks


def parse_rtf(text: str) -> list:
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("latin1"), text)
    text = text.replace("\\par", "\n\n").replace("\\line", "\n").replace("\\tab", " ")
    text = re.sub(r"\\\*?\\?[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    return parse_plain(html.unescape(text))


# ---------------------------------------------------------------- office zip

def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _xml_from(zf: zipfile.ZipFile, name: str):
    return ET.fromstring(zf.read(name))


def _docx(zf):
    root = _xml_from(zf, "word/document.xml")
    blocks = []
    body = next((n for n in root.iter() if _local(n.tag) == "body"), root)
    for node in body:
        kind = _local(node.tag)
        if kind == "p":
            text = _clean("".join(n.text or "" for n in node.iter() if _local(n.tag) in ("t", "tab")))
            if not text:
                continue
            style = ""
            for n in node.iter():
                if _local(n.tag) == "pStyle":
                    style = next(iter(n.attrib.values()), "")
            match = re.search(r"Heading\s*(\d)", style, re.I)
            if match:
                blocks.append(Block("heading", text, int(match.group(1))))
            elif "List" in style:
                if blocks and blocks[-1].kind == "list":
                    blocks[-1].text += "\n" + text
                else:
                    blocks.append(Block("list", text))
            else:
                blocks.append(Block("paragraph", text))
        elif kind == "tbl":
            rows = []
            for tr in node.iter():
                if _local(tr.tag) != "tr":
                    continue
                rows.append([_clean("".join(n.text or "" for n in tc.iter() if _local(n.tag) == "t"))
                             for tc in tr if _local(tc.tag) == "tc"])
            if rows:
                blocks.append(Block("table", rows=rows))
    meta = {}
    if "docProps/core.xml" in zf.namelist():
        core = _xml_from(zf, "docProps/core.xml")
        for node in core.iter():
            if node.text and _local(node.tag) in ("title", "creator", "subject"):
                meta[_local(node.tag)] = node.text
    return blocks, meta


def _xlsx(zf):
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        root = _xml_from(zf, "xl/sharedStrings.xml")
        for si in root:
            shared.append(_clean("".join(n.text or "" for n in si.iter() if _local(n.tag) == "t")))
    names = {}
    if "xl/workbook.xml" in zf.namelist():
        root = _xml_from(zf, "xl/workbook.xml")
        for i, node in enumerate(n for n in root.iter() if _local(n.tag) == "sheet"):
            names[i] = node.attrib.get("name", f"Sheet {i + 1}")
    blocks = []
    sheets = sorted(n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    for index, name in enumerate(sheets):
        label = names.get(index, f"Sheet {index + 1}")
        root = _xml_from(zf, name)
        rows = []
        for tr in root.iter():
            if _local(tr.tag) != "row":
                continue
            row = []
            for cell in tr:
                if _local(cell.tag) != "c":
                    continue
                value, inline = "", ""
                for n in cell.iter():
                    if _local(n.tag) == "v":
                        value = n.text or ""
                    if _local(n.tag) == "t":
                        inline += n.text or ""
                if cell.attrib.get("t") == "s" and value.isdigit() and int(value) < len(shared):
                    value = shared[int(value)]
                row.append(inline or value)
            if any(row):
                rows.append(row)
        blocks.append(Block("heading", label, 2, locator=f"sheet {label}"))
        if rows:
            blocks.append(Block("table", locator=f"sheet {label}", rows=rows))
    return blocks, {"sheets": len(sheets)}


def _pptx(zf):
    slides = sorted(
        (n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
        key=lambda n: int(re.search(r"(\d+)", n).group(1)),
    )
    blocks = []
    for index, name in enumerate(slides, 1):
        root = _xml_from(zf, name)
        lines = []
        for para in root.iter():
            if _local(para.tag) == "p":
                text = _clean("".join(n.text or "" for n in para.iter() if _local(n.tag) == "t"))
                if text:
                    lines.append(text)
        if lines:
            blocks.append(Block("heading", lines[0], 2, locator=f"slide {index}"))
            for line in lines[1:]:
                blocks.append(Block("list", line, locator=f"slide {index}"))
    return blocks, {"slides": len(slides)}


def _odf(zf):
    root = _xml_from(zf, "content.xml")
    blocks = []

    def text_of(node):
        return _clean("".join(node.itertext()))

    def walk(node):
        kind = _local(node.tag)
        if kind == "h":
            level = 1
            for key, value in node.attrib.items():
                if _local(key) == "outline-level":
                    level = int(value)
            if text_of(node):
                blocks.append(Block("heading", text_of(node), level))
            return
        if kind == "p":
            if text_of(node):
                blocks.append(Block("paragraph", text_of(node)))
            return
        if kind == "table":
            rows = []
            for tr in node.iter():
                if _local(tr.tag) == "table-row":
                    rows.append([text_of(tc) for tc in tr if _local(tc.tag) in ("table-cell", "covered-table-cell")])
            rows = [r for r in rows if any(r)]
            if rows:
                blocks.append(Block("table", rows=rows))
            return
        for child in node:
            walk(child)

    walk(root)
    return blocks, {}


def _epub(zf):
    blocks, meta = [], {}
    pages = sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
    for index, name in enumerate(pages, 1):
        page_blocks, page_meta = parse_html(zf.read(name).decode("utf-8", "replace"))
        for block in page_blocks:
            block.locator = f"chapter {index}"
        blocks.extend(page_blocks)
        if page_meta.get("title") and "title" not in meta:
            meta["title"] = page_meta["title"]
    meta["chapters"] = len(pages)
    return blocks, meta


# ---------------------------------------------------------------- pdf

def _pdf_string(raw: bytes) -> str:
    out, i = bytearray(), 0
    escapes = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("("): 40, ord(")"): 41, ord("\\"): 92}
    while i < len(raw):
        byte = raw[i]
        if byte == 92 and i + 1 < len(raw):
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt]); i += 2
            elif 48 <= nxt <= 55:
                j, value = i + 1, 0
                while j < len(raw) and j < i + 4 and 48 <= raw[j] <= 55:
                    value = value * 8 + raw[j] - 48; j += 1
                out.append(value & 255); i = j
            else:
                out.append(nxt); i += 2
        else:
            out.append(byte); i += 1
    data = bytes(out)
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", "replace")
    return data.decode("latin1", "replace")


def _pdf_page_text(content: bytes) -> list:
    lines, current = [], []
    token = re.compile(rb"\((?:\\.|[^\\()])*\)|<([0-9A-Fa-f\s]+)>|\b(Tj|TJ|'|\"|Td|TD|T\*)\b")
    for match in token.finditer(content):
        if match.group(2):
            op = match.group(2).decode()
            if op in ("Td", "TD", "T*") and current:
                lines.append(_clean(" ".join(current))); current = []
            continue
        raw = match.group(0)
        if raw.startswith(b"("):
            text = _pdf_string(raw[1:-1])
        else:
            hexed = re.sub(rb"\s+", b"", match.group(1) or b"")
            if len(hexed) % 2:
                hexed += b"0"
            try:
                text = _pdf_string(bytes.fromhex(hexed.decode()))
            except ValueError:
                continue
        if text.strip():
            current.append(text.strip())
    if current:
        lines.append(_clean(" ".join(current)))
    return [ln for ln in lines if ln]


def parse_pdf(data: bytes) -> tuple:
    blocks, warnings = [], []
    meta = {}
    for key in (b"Title", b"Author", b"Subject"):
        match = re.search(rb"/" + key + rb"\s*\((?:\\.|[^\\()])*\)", data)
        if match:
            meta[key.decode().lower()] = _pdf_string(match.group(0).split(b"(", 1)[1][:-1])
    streams = re.findall(rb"stream\r?\n(.*?)endstream", data, re.S)
    page = 0
    for stream in streams:
        content = stream.strip(b"\r\n")
        try:
            content = zlib.decompress(content)
        except zlib.error:
            pass
        if b"Tj" not in content and b"TJ" not in content:
            continue
        page += 1
        for line in _pdf_page_text(content):
            blocks.append(Block("paragraph", line, locator=f"page {page}"))
    if not blocks:
        warnings.append("No extractable text layer found. Scanned pages need OCR, which PageHarvest does not run.")
    meta["pages_with_text"] = page
    return blocks, meta, warnings


# ---------------------------------------------------------------- entry

def parse_file(path) -> Document:
    path = Path(path)
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"Unsupported format: {suffix or path.name}. Run doctor for the full list.")
    digest = hashlib.sha256(data).hexdigest()
    warnings, meta = [], {}
    if suffix == ".pdf":
        blocks, meta, warnings = parse_pdf(data)
    elif suffix in (".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub"):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            handler = {".docx": _docx, ".xlsx": _xlsx, ".pptx": _pptx, ".epub": _epub}.get(suffix, _odf)
            blocks, meta = handler(zf)
    else:
        text = data.decode("utf-8-sig", "replace")
        if suffix in (".md", ".markdown"):
            blocks = parse_markdown(text)
        elif suffix in (".html", ".htm"):
            blocks, meta = parse_html(text)
        elif suffix in (".csv", ".tsv"):
            blocks = parse_delimited(text, "\t" if suffix == ".tsv" else ",")
        elif suffix == ".json":
            blocks = parse_json(text)
        elif suffix == ".xml":
            blocks = parse_xml(text)
        elif suffix == ".rtf":
            blocks = parse_rtf(text)
        else:
            blocks = parse_plain(text)
    if not blocks:
        warnings.append("No readable blocks were found in this file.")
    return Document(str(path), suffix.lstrip("."), digest, len(data), blocks, meta, warnings)


def batch(folder, out_dir, recursive: bool = True) -> dict:
    folder, out_dir = Path(folder), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = "**/*" if recursive else "*"
    entries = []
    for path in sorted(folder.glob(pattern)):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED:
            continue
        if out_dir in path.parents:
            continue
        try:
            doc = parse_file(path)
            stem = re.sub(r"[^A-Za-z0-9]+", "_", str(path.relative_to(folder).with_suffix(""))).strip("_")
            (out_dir / f"{stem}.md").write_text(doc.markdown, encoding="utf-8")
            (out_dir / f"{stem}.json").write_text(doc.to_json(), encoding="utf-8")
            entries.append({"source": str(path), "title": doc.title, "words": doc.word_count,
                            "markdown": f"{stem}.md", "json": f"{stem}.json", "status": "ok"})
        except Exception as error:  # keep going, report every failure
            entries.append({"source": str(path), "status": "failed", "error": str(error)})
    manifest = {"folder": str(folder), "converted": sum(1 for e in entries if e["status"] == "ok"),
                "failed": sum(1 for e in entries if e["status"] != "ok"), "entries": entries}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def search_folder(folder, query: str, limit: int = 20) -> list:
    results = []
    for path in sorted(Path(folder).rglob("*")):
        if path.is_file() and path.suffix.lower() in SUPPORTED:
            try:
                doc = parse_file(path)
            except Exception:
                continue
            for hit in doc.search(query, limit=5):
                results.append({"source": str(path), "title": doc.title, **hit})
    results.sort(key=lambda h: -h["score"])
    return results[:limit]
