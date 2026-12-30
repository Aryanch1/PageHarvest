# Format notes

By Aryanmouli Cherupalli.

Office files are zip containers of XML, so headings, tables, sheets and slides are read from the native structure. EPUB chapters are read in file order with chapter locators. PDF text comes from content streams, so a scanned page with no text layer produces a clear warning instead of empty output. JSON lists of objects become tables. HTML scripts and styles are dropped before reading.
