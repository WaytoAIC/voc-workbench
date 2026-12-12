"""「评论闭环」三个 skill：和工作台用的是同一套规则，谁也不能自己跑偏。"""
import importlib.util
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACK = ROOT / "skills" / "评论闭环"


class SkillPackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("voc_export", ROOT / "skills" / "从工作台导出.py")
        cls.ex = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.ex)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = pathlib.Path(cls.tmp.name) / "地垫"
        cls.ex.export("品线/浴室地垫", cls.out)
        cls.mine = {r["声音"]: r for r in json.loads((cls.out / "行动卡.json").read_text(encoding="utf-8"))["行动表"]}
        cls.bench = {r["tag"]: r for r in json.loads((ROOT / "品线/浴室地垫/数据/loop.json").read_text(encoding="utf-8"))["rows"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_comments_same_decision_as_workbench(self):
        self.assertEqual(set(self.mine), set(self.bench))
        for t, b in self.bench.items():
            m = self.mine[t]
            self.assertEqual((m["人数"], m["占比"], m["用什么接"], m["比竞品差"], m["视频讲了"]), (b["count"], b["share"], b["action"], b["weak"], b["told"]), t)
            self.assertEqual((m["视频评论"] or {}).get("n"), (b["vc"] or {}).get("n"), t)

    def test_state_machine_is_the_same_file(self):
        self.assertEqual((PACK / "loopstate.py").read_bytes(), (ROOT / "现场分析" / "loopstate.py").read_bytes(), "改了一边，把另一边也拷过去")

    def test_thresholds_match_workbench(self):
        R = json.loads((PACK / "口径.json").read_text(encoding="utf-8"))
        cfg = json.loads((ROOT / "品线/浴室地垫/voc.config.json").read_text(encoding="utf-8"))
        L, C = cfg["loop"]["thresholds"], cfg["thresholds"]["compare"]
        self.assertEqual((R["上表"]["抱怨至少几人"], R["上表"]["好评至少几人"], R["视频讲得少"]["不到"], R["竞品更差"]["倍数"], R["竞品更差"]["竞品至少百分点"]),
                         (L["row_min_neg"], L["row_min_pos"], L["claim_low_share"], L["comp_worse_ratio"], L["comp_worse_min"]))
        self.assertEqual((R["比竞品差"]["倍数"], R["比竞品差"]["高出百分点"], R["比竞品差"]["至少几人"]), (C["weak_ratio"], C["weak_margin_pct"], C["weak_min_count"]))
        self.assertEqual(R["验证"], {k: cfg["loop"]["verify"][k] for k in R["验证"]})

    def test_own_test_paper_passes(self):
        p = subprocess.run([sys.executable, str(PACK / "考卷.py")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(p.returncode, 0, p.stdout.decode("utf-8", "replace")[-1500:])

    def test_skills_are_wired_and_mention_real_commands(self):
        cmds = set(re.findall(r'sub\.add_parser\("(\w+)"\)', (PACK / "voc.py").read_text(encoding="utf-8"))) | {"look", "vocab", "batch", "check", "decide", "sample", "score", "status"}
        for s in ("评论变行动卡", "归类抽查", "行动卡复盘"):
            t = (PACK / s / "SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(t.startswith("---\nname: %s\n" % s), s)
            for c in re.findall(r"PY voc\.py (\w+)", t):
                self.assertIn(c, cmds, s)
            for d in (".claude", ".agents"):
                self.assertTrue((ROOT / d / "skills" / s / "SKILL.md").exists(), f"{d} 里没接上 {s}")

    def test_example_has_no_account_names_or_keys(self):
        t = (PACK / "示例" / "地垫" / "评论.json").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"@\w", t))
        self.assertIsNone(re.search(r"[\w.]+@[\w-]+\.\w+", t))


if __name__ == "__main__":
    unittest.main()
