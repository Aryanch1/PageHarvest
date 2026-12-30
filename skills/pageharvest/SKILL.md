---
name: pageharvest
description: Read local documents as Markdown or structured JSON with citations. Use for PDF, Word, spreadsheet, slides, EPUB, HTML and data files.
---

# PageHarvest

By Aryanmouli Cherupalli.

Convert before you read. Run `python3 -m pageharvest parse FILE` for Markdown, add `--format json` for structure, and `--format chunks` for long documents. Search a folder with `python3 -m pageharvest search FOLDER "query"` and cite the locator printed with each hit. Ask before uploading any document to a remote service. Scanned pages without a text layer need OCR, which this tool does not run.
