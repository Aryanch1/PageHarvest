# PageHarvest

By Aryanmouli Cherupalli.

Turn local documents into clean Markdown and structured JSON that an agent or a language model can read with citations. Everything runs on your own machine. No network. No model download. No API key.

## Why

Documents arrive as PDFs, Word files, spreadsheets, slides, web pages and exports. Models read Markdown and JSON far better than any of those. PageHarvest reads the file you already have, keeps headings, lists, tables and code in reading order, and stamps every block with a locator so an answer can cite the page, slide, sheet or section behind it.

## Supported formats

PDF with a text layer, DOCX, XLSX, PPTX, ODT, ODS, ODP, EPUB, HTML, Markdown, CSV, TSV, JSON, XML, RTF, plain text and log files.

Scanned image pages need OCR. PageHarvest does not bundle OCR and says so plainly when a PDF has no text layer.

## Quick start

```bash
python3 -m pageharvest demo
python3 -m pageharvest parse report.pdf
python3 -m pageharvest parse report.pdf --format json -o report.json
python3 -m pageharvest parse notes.docx --format chunks --max-chars 4000
python3 -m pageharvest batch ./documents -o ./converted
python3 -m pageharvest search ./documents "delivery terms"
python3 -m pageharvest inspect slides.pptx
python3 -m pageharvest doctor
```

## What you get

Markdown keeps the document shape. Headings stay headings. Tables stay tables. Lists stay lists.

JSON carries the full structure: title, format, SHA 256 fingerprint, word count, metadata, warnings, outline, tables, and every block with its kind, text and locator.

Chunks split a long document into model sized pieces. Each chunk keeps its current heading and the locators it covers, so a retrieval step can cite where a passage came from.

Search ranks matching blocks across one file or a whole folder and prints a snippet with its locator.

Batch converts a folder in one run and writes a manifest naming every file that converted and every file that failed, with the reason.

## Python use

```python
from pageharvest import parse_file, batch, search_folder

doc = parse_file("report.pdf")
print(doc.markdown)
print(doc.to_json())
print(doc.chunks(4000))
print(doc.search("delivery terms"))
```

## Design notes

The parser is deterministic. The same file always produces the same output, so conversions can be diffed, cached and tested. Office formats are read from their native XML inside the zip container, never by converting through a second tool. PDF text is read from the content streams, compressed or plain, with page locators.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

26 tests cover every format, chunking, search, batch conversion and the command line.

## License

MIT. Copyright (c) Aryanmouli Cherupalli.
