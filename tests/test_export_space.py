import os
import tempfile
import unittest
import zipfile
from pathlib import Path

import export_space


class ExportSpaceTests(unittest.TestCase):
    def test_wiki_base_strips_wiki_suffix(self):
        self.assertEqual(
            export_space.wiki_base("https://acme.atlassian.net/wiki/"),
            "https://acme.atlassian.net",
        )

    def test_wiki_url_joins_site_and_poll_path(self):
        base = "https://acme.atlassian.net"
        self.assertEqual(
            export_space.wiki_url(base, "rest/internals/1.0/io/export/spe-1"),
            "https://acme.atlassian.net/wiki/rest/internals/1.0/io/export/spe-1",
        )
        self.assertEqual(
            export_space.wiki_url(base, "https://acme.atlassian.net/wiki/download/x"),
            "https://acme.atlassian.net/wiki/download/x",
        )

    def test_form_parser_reads_token_poll_and_download(self):
        page = """
        <form>
          <input type="hidden" name="atl_token" value="abc123"/>
          <meta name="ajs-pollURI" content="rest/internals/1.0/io/export/spe-9">
        </form>
        """
        form = export_space.parse_form(page)
        self.assertEqual(form.atl_token, "abc123")
        self.assertEqual(form.poll_uri, "rest/internals/1.0/io/export/spe-9")
        done = export_space.parse_form(
            '<a class="space-export-download-path" href="/wiki/download/export.zip">Download</a>'
        )
        self.assertEqual(done.download_href, "/wiki/download/export.zip")

    def test_env_file_does_not_override_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("CONFLUENCE_SPACE_KEY=FROMFILE\nOTHER=1\n", encoding="utf-8")
            old = os.environ.get("CONFLUENCE_SPACE_KEY")
            os.environ["CONFLUENCE_SPACE_KEY"] = "ALREADY"
            os.environ.pop("OTHER", None)
            try:
                export_space.load_env_file(path)
                self.assertEqual(os.environ["CONFLUENCE_SPACE_KEY"], "ALREADY")
                self.assertEqual(os.environ["OTHER"], "1")
            finally:
                if old is None:
                    os.environ.pop("CONFLUENCE_SPACE_KEY", None)
                else:
                    os.environ["CONFLUENCE_SPACE_KEY"] = old
                os.environ.pop("OTHER", None)

    def test_extract_strips_space_folder_and_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "space.zip"
            with zipfile.ZipFile(raw, "w") as archive:
                archive.writestr("/", "")
                archive.writestr("TEAM/index.html", "<html></html>")
                archive.writestr("TEAM/Page_1.html", "hello")
                archive.writestr("TEAM/attachments/10/20.pdf", b"%PDF")
            site = export_space.extract_site(raw, Path(tmp) / "site")
            self.assertTrue((site / "index.html").is_file())
            self.assertTrue((site / "attachments" / "10" / "20.pdf").is_file())

            evil = Path(tmp) / "evil.zip"
            with zipfile.ZipFile(evil, "w") as archive:
                archive.writestr("../evil.txt", "nope")
            with self.assertRaises(export_space.ExportError):
                export_space.extract_site(evil, Path(tmp) / "bad")

    def test_retention_keeps_newest_days(self):
        found = ["2026-12-01", "2026-12-02", "2026-12-03"]
        self.assertEqual(
            export_space.dates_to_keep(found, "2026-12-04", 2),
            ["2026-12-03", "2026-12-04"],
        )

    def test_catalog_links_to_each_day(self):
        page = export_space.build_catalog("TEAM", ["2026-12-29"], "2026-12-29 06:00")
        self.assertIn('href="daily/2026-12-29/index.html"', page)
        self.assertIn("TEAM", page)

    def test_zip_site_root_finds_space_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "space.zip"
            with zipfile.ZipFile(raw, "w") as archive:
                archive.writestr("TEAM/index.html", "<html></html>")
                archive.writestr("TEAM/Page_1.html", "hello")
            with zipfile.ZipFile(raw) as archive:
                self.assertEqual(export_space.zip_site_root(archive), ["TEAM"])

    def test_content_type_html(self):
        self.assertTrue(export_space.content_type(Path("index.html")).startswith("text/html"))


if __name__ == "__main__":
    unittest.main()
