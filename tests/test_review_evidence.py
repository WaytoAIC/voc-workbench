"""商品原话与视频评论的来源口径。"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "现场分析"))
import os
from unittest.mock import patch

with patch.dict(os.environ, VOC_CONFIG=str(pathlib.Path(__file__).resolve().parents[1] / "品线/浴室地垫/voc.config.json")):
    import detail
import loopstate


class EvidenceTest(unittest.TestCase):
    def test_variants_and_privacy(self):
        rows = [{"sku": sku, "rid": str(i), "en": sku, "author": "private",
                 "tags": ["薄"], "star": star, "t": 1700000000000}
                for i, (sku, star) in enumerate([("gray", 1), ("pink", 2), ("pink", 1)])]
        ev = detail._review_evidence("P", rows + [{}])
        self.assertEqual([x["star"] for x in ev if x["sku"] == "pink"], [2, 1])
        self.assertEqual(len({x["ref"] for x in ev}), 3)
        self.assertTrue(all(x["date"] and not {"rid", "author"} & x.keys() for x in ev))
        self.assertEqual(detail._review_evidence("P", rows[::-1]), ev[::-1])

    def test_old_sample_is_not_a_product_endorsement(self):
        vc = {"n": 3, "ex": [["text", "", "品类爆款"]]}
        loop = {"rows": [{"tag": "薄", "vc": vc}],
                "cards": [{"id": "C", "tag": "薄", "status": "待决定", "why": ["视频评论区里 3 条"]}]}
        view = loopstate.apply(loop, {"cards": {}}, {})
        scope = view["rows"][0]["videoScope"]
        for label in ["本款视频 0 条", "品类爆款 1 条", "来源待核 2 条", "仅供参考"]:
            self.assertIn(label, scope)
        self.assertEqual(view["cards"][0]["why"], [scope])
        self.assertEqual(loop["cards"][0]["why"], ["视频评论区里 3 条"])
        self.assertEqual(view["byStatus"]["待决定"], 1)

    def test_complete_source_counts(self):
        scope = loopstate.video_scope({"n": 5, "sources": {"对标品": 2, "竞品": 3}})
        self.assertIn("本款视频 2 条", scope)
        self.assertIn("竞品视频 3 条", scope)
        self.assertNotIn("来源待核", scope)
