"""离线验证下载白名单、可追溯正文和矢量原图提取。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paper_source as source


def pdf_bytes(title="An example paper"):
    with pymupdf.open() as doc:
        doc.set_metadata({"author": "Author in metadata"})
        page = doc.new_page()
        page.insert_text((48, 50), title + "\nAbstract\nWe compare two synthetic models of agents and their environment.")
        page = doc.new_page()
        page.draw_rect((50, 70, 475, 160), color=(0, .4, .8))
        page.insert_text((80, 100), "A causal graph")
        page.insert_text((50, 180), "Figure 2: Overview of how the model and its variables interact.")
        page.insert_text((50, 230), "Conclusion\nThe two models agree on the ordinary trajectory.")
        return doc.tobytes()


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for key in ("CONTENT", "CACHE"):
            mock = patch.object(source, key, self.root / key.lower())
            mock.start()
            self.addCleanup(mock.stop)
        self.log = []

    def prepare(self, paper, mode="standard"):
        return source.prepare_source(str(paper), "test-id", mode, self.log.append)

    def test_arxiv_cache_shared_between_modes(self):
        with patch.object(source, "_download", return_value=pdf_bytes()) as download:
            first = self.prepare("https://arxiv.org/pdf/2612.27078v2.pdf?download=1#page=3")
            with patch.object(source, "_extract", side_effect=AssertionError("重复解析")):
                second = self.prepare("arXiv:2612.27078v2", "deep")
            download.assert_called_once_with("2612.27078v2")
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(first["source"], "https://arxiv.org/abs/2612.27078v2")
        self.assertEqual(first["authors"], "Author in metadata")
        self.assertEqual(first["pages"], 2)
        self.assertIn("[Page 2]", second["text"])
        self.assertEqual(first["figures"], second["figures"])
        fig = first["figures"][0]
        self.assertEqual((fig["label"], fig["page"]), ("Figure 2", 2))
        self.assertIn("Overview", fig["caption"])
        self.assertTrue((source.CONTENT / fig["src"]).read_bytes().startswith(b"\x89PNG"))
        self.assertTrue((source.CONTENT / first["source_pdf"]).is_file())

    def test_upload_and_changed_local_file(self):
        file = source.CONTENT / "uploads" / "本地论文.pdf"
        file.parent.mkdir(parents=True)
        file.write_bytes(pdf_bytes())
        one = self.prepare("uploads/本地论文.pdf", "quick")
        self.assertEqual(one["source"], file.name)
        self.assertNotIn("Author in metadata", one["text"])
        self.assertEqual(one["authors"], "")
        self.assertNotIn(str(self.root), str(one))
        file.write_bytes(pdf_bytes("Revised paper"))
        two = self.prepare(file)
        self.assertIn("Revised paper", two["text"])
        self.assertNotEqual(one["source_pdf"], two["source_pdf"])
        self.assertNotEqual(one["figures"][0]["src"], two["figures"][0]["src"])
        self.assertTrue((source.CONTENT / one["source_pdf"]).is_file())

    def test_invalid_source_is_not_fetched(self):
        with patch.object(source, "_download") as download:
            for bad in ("https://arxiv.org.example/abs/2612.27078",
                        "https://arxiv.org@other.invalid/pdf/2612.27078",
                        "https://arxiv.org/abs/../../local",
                        "http://arxiv.org/pdf/2612.27078", "uploads/../file.pdf"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.prepare(bad)
            download.assert_not_called()
        for redirect in ("https://example.org/pdf", "http://arxiv.org/pdf/2612.27078"):
            with self.assertRaises(ValueError):
                source._ArxivRedirect().redirect_request(None, None, 302, "", {}, redirect)

    def test_non_pdf_is_not_cached(self):
        with patch.object(source, "_download", return_value=b"not a pdf"):
            with self.assertRaisesRegex(ValueError, "PDF"):
                self.prepare("2612.27078")
        self.assertFalse(source.CONTENT.exists())

    def test_text_budget_retains_original_page_numbers(self):
        pages = ["Title\n" + "a" * 5000] + ["b" * 5000] * 6
        pages.extend(["x" * 4000 + "\nConclusion\nKey result", "References\nExample",
                      "bibliography", "Appendix A\nProof of Theorem 1"])
        quick = source._select_text(pages, source.LIMITS["quick"][0], {4})
        self.assertLessEqual(len(quick), source.LIMITS["quick"][0])
        self.assertIn("[Page 1]\nTitle", quick)
        self.assertIn("[Page 4]", quick)
        self.assertIn("[Page 8]", quick)
        self.assertIn("Key result", quick)
        deep = source._select_text(pages, source.LIMITS["deep"][0], set())
        self.assertIn("[Page 11]\nAppendix A", deep)
        self.assertNotIn("[Page 9]", deep)
