"""Documents through the outside tools (Poppler, LibreOffice). Each test is skipped when its tool is missing;
with DAMEDASHI_REQUIRE_TOOLS=1 a missing tool is an error."""
import importlib.util
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from damedashi import capture


class Documents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "資料 1"          # a space and Japanese in the path
        self.dir.mkdir()

    def need(self, *found):
        if not all(found):
            if os.environ.get("DAMEDASHI_REQUIRE_TOOLS") == "1":
                self.fail("a tool is missing")
            self.skipTest("needs the outside tools")

    def take(self, path):
        pages = capture.Pages(self.dir / "p")
        kind = capture.add_source(pages, str(path), ("desktop",), None)
        return kind, pages, " ".join(x["text"] for x in pages.text[1])

    def test_pdf(self):
        self.need(shutil.which("pdftoppm"), shutil.which("pdftotext"))
        f = self.dir / "a.pdf"
        Image.new("RGB", (800, 400), "white").save(f)
        kind, pages, _ = self.take(f)
        self.assertEqual((kind, pages.n), ("slide", 1))

    def test_markdown(self):
        self.need(shutil.which("pdftoppm"), shutil.which("pdftotext"), importlib.util.find_spec("markdown"), importlib.util.find_spec("playwright"))
        f = self.dir / "a.md"
        f.write_text("# 見出し\n\nhello damedashi", encoding="utf-8")
        kind, pages, text = self.take(f)
        self.assertEqual((kind, pages.n), ("doc", 1))
        self.assertIn("damedashi", text)

    def test_office(self):
        self.need(shutil.which("pdftoppm"), shutil.which("pdftotext"), capture.soffice())
        f = self.dir / "a.rtf"
        f.write_text(r"{\rtf1\ansi hello damedashi}", encoding="ascii")
        kind, pages, text = self.take(f)
        self.assertEqual((kind, pages.n), ("doc", 1))
        self.assertIn("damedashi", text)


if __name__ == "__main__":
    unittest.main()
