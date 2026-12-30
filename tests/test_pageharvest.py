import json
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from pageharvest import batch, parse_file, search_folder
from pageharvest.cli import main
from pageharvest.core import parse_html, parse_json, parse_markdown, parse_pdf, parse_rtf


class PageHarvestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, content, mode="w"):
        path = self.dir / name
        if mode == "wb":
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def test_markdown_headings_table_code(self):
        blocks = parse_markdown("# Title\n\nHello world.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n```\ncode\n```\n")
        kinds = [b.kind for b in blocks]
        self.assertEqual(kinds, ["heading", "paragraph", "table", "code"])
        self.assertEqual(blocks[2].rows[1], ["1", "2"])

    def test_markdown_list_merges(self):
        blocks = parse_markdown("- one\n- two\n")
        self.assertEqual(len(blocks), 1)
        self.assertIn("two", blocks[0].markdown())

    def test_html_title_table_and_script_skip(self):
        blocks, meta = parse_html(
            "<title>Brief</title><script>secret()</script><h1>Head</h1><p>Body text</p>"
            "<table><tr><th>City</th></tr><tr><td>Glassboro</td></tr></table>")
        self.assertEqual(meta["title"], "Brief")
        self.assertNotIn("secret", " ".join(b.text for b in blocks))
        self.assertEqual([b for b in blocks if b.kind == "table"][0].rows[1], ["Glassboro"])

    def test_csv_becomes_markdown_table(self):
        doc = parse_file(self.write("a.csv", "City,Orders\nGlassboro,42\n"))
        self.assertIn("| Glassboro | 42 |", doc.markdown)
        self.assertEqual(len(doc.tables), 1)

    def test_tsv(self):
        doc = parse_file(self.write("a.tsv", "A\tB\n1\t2\n"))
        self.assertEqual(doc.tables[0]["rows"][0], ["A", "B"])

    def test_json_list_of_objects_table(self):
        blocks = parse_json('{"people": [{"name": "Aryan", "city": "Glassboro"}]}')
        table = [b for b in blocks if b.kind == "table"][0]
        self.assertEqual(table.rows[0], ["name", "city"])
        self.assertEqual(table.rows[1][0], "Aryan")

    def test_rtf(self):
        blocks = parse_rtf(r"{\rtf1\ansi Hello\par World}")
        self.assertIn("Hello", blocks[0].text)

    def test_plain_uppercase_heading(self):
        doc = parse_file(self.write("a.txt", "REPORT TITLE\n\nSome body text here.\n"))
        self.assertEqual(doc.blocks[0].kind, "heading")

    def test_docx_heading_and_table(self):
        path = self.dir / "a.docx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("word/document.xml",
                        '<w:document xmlns:w="urn:x"><w:body>'
                        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Notes</w:t></w:r></w:p>'
                        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
                        "</w:body></w:document>")
        doc = parse_file(path)
        self.assertEqual(doc.title, "Notes")
        self.assertEqual(doc.tables[0]["rows"], [["Cell"]])

    def test_xlsx_shared_strings(self):
        path = self.dir / "a.xlsx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("xl/sharedStrings.xml",
                        '<sst xmlns="urn:x"><si><t>City</t></si><si><t>Glassboro</t></si></sst>')
            zf.writestr("xl/workbook.xml", '<workbook xmlns="urn:x"><sheets><sheet name="Orders"/></sheets></workbook>')
            zf.writestr("xl/worksheets/sheet1.xml",
                        '<worksheet xmlns="urn:x"><sheetData><row><c t="s"><v>0</v></c></row>'
                        '<row><c t="s"><v>1</v></c><c><v>42</v></c></row></sheetData></worksheet>')
        doc = parse_file(path)
        self.assertIn("Glassboro", doc.markdown)
        self.assertEqual(doc.blocks[0].locator, "sheet Orders")

    def test_pptx_slide_locator(self):
        path = self.dir / "a.pptx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("ppt/slides/slide1.xml",
                        '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:p><a:r><a:t>Launch</a:t></a:r></a:p>'
                        '<a:p><a:r><a:t>Ship it</a:t></a:r></a:p></p:sld>')
        doc = parse_file(path)
        self.assertEqual(doc.blocks[0].locator, "slide 1")
        self.assertEqual(doc.metadata["slides"], 1)

    def test_odt(self):
        path = self.dir / "a.odt"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("content.xml",
                        '<office:document xmlns:office="urn:o" xmlns:text="urn:t"><office:body>'
                        '<text:h text:outline-level="1">Memo</text:h><text:p>Body</text:p>'
                        "</office:body></office:document>")
        doc = parse_file(path)
        self.assertEqual(doc.title, "Memo")

    def test_epub_chapters(self):
        path = self.dir / "a.epub"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("ch1.xhtml", "<html><body><h1>One</h1><p>Start</p></body></html>")
            zf.writestr("ch2.xhtml", "<html><body><h1>Two</h1><p>Next</p></body></html>")
        doc = parse_file(path)
        self.assertEqual(doc.metadata["chapters"], 2)
        self.assertEqual(doc.blocks[-1].locator, "chapter 2")

    def test_pdf_text_and_metadata(self):
        content = b"BT (Delivery terms are net thirty) Tj ET"
        pdf = (b"%PDF-1.4\n1 0 obj<</Title (Contract)>>endobj\n"
               b"2 0 obj<</Length " + str(len(content)).encode() + b">>stream\n" + content + b"\nendstream endobj")
        blocks, meta, warnings = parse_pdf(pdf)
        self.assertEqual(meta["title"], "Contract")
        self.assertEqual(blocks[0].locator, "page 1")
        self.assertIn("Delivery terms", blocks[0].text)

    def test_pdf_compressed_stream(self):
        raw = zlib.compress(b"BT (Compressed words) Tj ET")
        pdf = b"%PDF stream\n" + raw + b"\nendstream"
        blocks, _, _ = parse_pdf(pdf)
        self.assertIn("Compressed words", blocks[0].text)

    def test_pdf_no_text_warns(self):
        blocks, _, warnings = parse_pdf(b"%PDF no streams")
        self.assertEqual(blocks, [])
        self.assertIn("OCR", warnings[0])

    def test_document_json_shape(self):
        doc = parse_file(self.write("a.md", "# Title\n\nBody.\n"))
        data = json.loads(doc.to_json())
        self.assertEqual(data["title"], "Title")
        self.assertEqual(len(data["sha256"]), 64)
        self.assertEqual(data["outline"][0]["text"], "Title")

    def test_chunks_keep_heading_and_limit(self):
        body = "\n\n".join("word " * 120 for _ in range(6))
        doc = parse_file(self.write("a.md", "# Guide\n\n" + body))
        chunks = doc.chunks(600)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(c["chars"] <= 700 for c in chunks))
        self.assertEqual(chunks[0]["heading"], "Guide")

    def test_chunks_reject_tiny_limit(self):
        doc = parse_file(self.write("a.md", "# T\n\nBody"))
        with self.assertRaises(ValueError):
            doc.chunks(50)

    def test_search_ranks_and_cites(self):
        doc = parse_file(self.write("a.md", "# T\n\nDelivery terms here.\n\nOther words.\n"))
        hits = doc.search("delivery terms")
        self.assertEqual(len(hits), 1)
        self.assertIn("Delivery", hits[0]["snippet"])

    def test_search_empty_query(self):
        doc = parse_file(self.write("a.md", "# T\n\nBody"))
        self.assertEqual(doc.search("  "), [])

    def test_batch_manifest(self):
        self.write("a.md", "# A\n\nBody")
        self.write("b.csv", "X,Y\n1,2\n")
        self.write("skip.bin", "nope")
        manifest = batch(self.dir, self.dir / "out")
        self.assertEqual(manifest["converted"], 2)
        self.assertTrue((self.dir / "out" / "manifest.json").exists())

    def test_search_folder(self):
        self.write("a.md", "# A\n\nHarbor gate opens.")
        self.write("b.md", "# B\n\nNothing here.")
        hits = search_folder(self.dir, "harbor gate")
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0]["source"].endswith("a.md"))

    def test_unsupported_format(self):
        with self.assertRaises(ValueError):
            parse_file(self.write("a.xyz", "data"))

    def test_cli_parse_and_doctor_and_inspect(self):
        path = self.write("a.md", "# Title\n\nBody text.")
        out = self.dir / "out.md"
        self.assertEqual(main(["parse", str(path), "-o", str(out)]), 0)
        self.assertIn("# Title", out.read_text())
        self.assertEqual(main(["doctor"]), 0)
        self.assertEqual(main(["inspect", str(path)]), 0)

    def test_cli_demo(self):
        self.assertEqual(main(["demo", "--output", str(self.dir / "demo")]), 0)
        self.assertTrue((self.dir / "demo" / "converted" / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
