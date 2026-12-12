from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
CONFIG = (ROOT / "moviu_server" / "config.py").read_text(encoding="utf-8")
VERSION_MATCH = re.search(r'^VERSION = "([^"]+)"$', CONFIG, re.MULTILINE)
if VERSION_MATCH is None:
    raise RuntimeError("Could not read VERSION from moviu_server/config.py")
VERSION = VERSION_MATCH.group(1)


class SiteParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.assets: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if element_id := attributes.get("id"):
            self.ids.add(element_id)
        if tag == "a" and (href := attributes.get("href")):
            self.links.append(href)
        if tag in {"script", "img"} and (src := attributes.get("src")):
            self.assets.add(src)
        if (
            tag == "link"
            and attributes.get("rel") in {"stylesheet", "icon", "preload"}
            and (href := attributes.get("href"))
        ):
            self.assets.add(href)


class GitHubPagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (SITE / "index.html").read_text(encoding="utf-8")
        cls.parser = SiteParser()
        cls.parser.feed(cls.html)

    def test_local_assets_exist(self) -> None:
        for asset in self.parser.assets:
            parsed = urlparse(asset)
            if not parsed.scheme:
                self.assertTrue((SITE / parsed.path).is_file(), asset)

    def test_internal_navigation_targets_exist(self) -> None:
        for link in self.parser.links:
            if link.startswith("#") and len(link) > 1:
                self.assertIn(link[1:], self.parser.ids, link)

    def test_downloads_use_release_artifact_names(self) -> None:
        expected = {
            "MoviuPrintServer-Windows-x86_64.exe",
            "MoviuPrintServer-Linux-x86_64",
        }
        download_names = {
            Path(urlparse(link).path).name
            for link in self.parser.links
            if "/releases/latest/download/" in link
        }
        self.assertEqual(download_names, expected)

    def test_displayed_release_matches_application_version(self) -> None:
        self.assertIn(f"Versión actual <strong>v{VERSION}</strong>", self.html)
        self.assertIn(f"Moviu Print Server <strong>v{VERSION}</strong>", self.html)
        self.assertEqual((SITE / "version.txt").read_text(encoding="ascii").strip(), f"v{VERSION}")

    def test_core_message_is_present(self) -> None:
        plain_text = re.sub(r"<[^>]+>", " ", self.html).lower()
        self.assertIn("100% construido con vibe coding", plain_text)
        self.assertIn("qz tray", plain_text)
        self.assertIn("jsprintmanager", plain_text)
        self.assertIn("certificado", plain_text)
        self.assertIn("odoo iot", plain_text)
        self.assertIn("sin depender de odoo iot", plain_text)
        self.assertIn("punto de venta", plain_text)
        self.assertIn("back office", plain_text)
        self.assertIn("addons que conectan el punto de venta", plain_text)
        self.assertIn("con moviu para imprimir directamente", plain_text)

    def test_print_examples_share_a_simulated_request(self) -> None:
        code = self.html.split("<code data-code>", 1)[1].split("</code>", 1)[0]
        request = re.sub(r"<[^>]+>", "", code)
        self.assertIn("https://127.0.0.1:9000/api/print", request)
        self.assertIn('"X-API-Key": "TU_API_KEY"', request)
        self.assertIn('mode: "html"', request)
        self.assertIn("simulate: true", request)
        self.assertIn("data-example-select", self.html)
        self.assertIn("data-example-mode", code)
        self.assertIn("data-example-content", code)
        self.assertCountEqual(
            re.findall(r'<template data-example="([^"]+)"', self.html),
            ["ticket", "qr", "barcode", "zpl", "tspl", "epl", "cpcl"],
        )

    def test_odoo_addons_contact_is_available(self) -> None:
        story_contact = self.html.split('class="story-odoo-contact"', 1)[1].split("</div>", 1)[0]

        self.assertIn('href="mailto:daniel@dawnpy.com"', story_contact)
        self.assertIn("Consultar por los addons", story_contact)
        self.assertIn("daniel@dawnpy.com", story_contact)
        self.assertIn('data-lucide="boxes"', self.html)
        self.assertIn('data-lucide="mail"', self.html)

    def test_pages_workflow_deploys_site_directory(self) -> None:
        workflow = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
        push_paths = workflow.split("    paths:", 1)[1].split("  workflow_dispatch:", 1)[0]
        self.assertIn("actions/deploy-pages@v4", workflow)
        self.assertRegex(workflow, r"path:\s*site")
        self.assertIn("moviu_server/config.py", push_paths)
        self.assertIn("tests/test_site.py", push_paths)
        self.assertLess(
            workflow.index("python -m unittest tests.test_site"),
            workflow.index("actions/deploy-pages@v4"),
        )

    def test_content_remains_visible_without_javascript(self) -> None:
        stylesheet = (SITE / "styles.css").read_text(encoding="utf-8")
        self.assertRegex(stylesheet, r"\.reveal\s*\{\s*opacity:\s*1")
        self.assertIn(".enhanced .reveal", stylesheet)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for JavaScript tests")
    def test_theme_preference(self) -> None:
        subprocess.run(["node", "--test", "tests/js/theme.test.js"], cwd=ROOT, check=True)


if __name__ == "__main__":
    unittest.main()
