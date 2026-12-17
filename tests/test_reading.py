"""预处理模式的离线测试，不需要网络、模型或私人论文。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reading
import render


def sample(mode="quick"):
    blocks = []
    for name in reading.SECTIONS[mode]:
        blocks.append({"type": "section", "title": name})
        if name == "模拟审稿":
            dims = [{"name": key, "grade": "mixed", "note": "现有例子只能说明可行性。"}
                    for key in ("选题眼光", "方法成熟度", "实验诚意", "写作功力", "影响力预判")]
            blocks.append({"type": "review", "dimensions": dims, "overall": "Borderline"})
        else:
            blocks.append({"type": "p", "text": "三条鱼组成一个鱼群。", "evidence": "第 1–2 页"})
    blocks.append({"type": "takeaway", "text": "边界取决于希望解释的动作。"})
    return {"title": "Fish", "authors": ["A", "B"], "tags": ["行为", "模型", "运动"],
            "summary": "不同视角下的鱼群。", "blocks": blocks}


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.source = {"text": "[Page 1]\nA\n[Page 2]\nB", "pages": 2, "figures": [],
                       "source": "fish.pdf", "source_pdf": "uploads/abc.pdf"}

    def read(self, data, mode="quick"):
        return reading.parse_reading(json.dumps(data, ensure_ascii=False), self.source, mode, "fish")

    def test_modes_render_with_controlled_metadata(self):
        for mode, count in (("quick", 3), ("standard", 6), ("deep", 15)):
            with self.subTest(mode=mode):
                prompt = reading.build_prompt(self.source, mode)
                self.assertIn(self.source["text"], prompt)
                self.assertNotIn("uploads/abc.pdf", prompt)
                data = sample(mode)
                data.update(id="../elsewhere", source_pdf="../wrong", version="original")
                raw = "```json\n" + json.dumps(data) + "\n```"
                obj = reading.parse_reading(raw, self.source, mode, "fish")
                self.assertEqual((obj["id"], obj["version"], obj["source_pdf"]), ("fish", mode, "uploads/abc.pdf"))
                html = render.render_blocks(obj["blocks"], Path.cwd(), True)
                self.assertEqual(html.count('<h2 class="sec">'), count)
                self.assertEqual(html.count('class="dim-grade '), 5 if mode != "quick" else 0)

    def test_figure_from_ref_or_matching_label_only(self):
        self.source["figures"] = [{"src": "assets/fish/f.png", "page": 2, "label": "Figure 4", "caption": "Fish"}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(reading, "CONTENT", Path(tmp)):
            path = Path(tmp) / "assets/fish/f.png"
            path.parent.mkdir(parents=True)
            path.touch()
            data = sample()
            data["blocks"][1]["evidence"] = "第 2 页，图 4"
            explicit = {"type": "figure", "ref": "F1", "caption": "单条鱼", "src": "../wrong.png"}
            data["blocks"].insert(2, explicit)
            blocks = self.read(data)["blocks"]
            self.assertEqual([b.get("src") for b in blocks if b["type"] == "figure"], ["assets/fish/f.png"])
            self.assertEqual(blocks[2]["caption"], "单条鱼")
            data["blocks"].pop(2)
            self.assertEqual(self.read(data)["blocks"][2]["src"], "assets/fish/f.png")
            path.unlink()
            data["blocks"].insert(2, explicit)
            self.assertFalse(any(b["type"] == "figure" for b in self.read(data)["blocks"]))

    def test_malformed_blocks_and_references_fail(self):
        for item in ({"type": "p", "text": "x", "evidence": "第 1–3 页"},
                     {"type": "p", "text": "x", "evidence": "Page 0"},
                     {"type": "p", "text": "[不要点击](javascript:alert(1))"},
                     {"type": "table", "headers": ["A", "B"], "rows": [[1]]},
                     {"type": "review", "dimensions": []}, {"type": "tool_call"}, "bad"):
            with self.subTest(block=item), self.assertRaises(ValueError):
                data = sample()
                data["blocks"][1] = item
                self.read(data)

    def test_rejects_truncated_output_events_and_missing_content(self):
        for raw in ('{"title":"x"', '{"type":"item.completed","item":{}}',
                    '{"blocks":[],"blocks":[]}', json.dumps(sample()) + "\n{}"):
            with self.subTest(raw=raw[:25]), self.assertRaises(ValueError):
                reading.parse_reading(raw, self.source, "quick", "fish")
        for index in (0, 1, -1):
            data = sample()
            data["blocks"].pop(index)
            with self.assertRaises(ValueError):
                self.read(data)
