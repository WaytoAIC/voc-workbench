"""行动卡的状态、卡住巡检、慢圈读回、快圈读回（TikHub 打桩）、评测打分、每周运转、新版页面。
只用标准库；不联网、不调模型、不花额度。跑法：python3 -m unittest discover -s tests
"""
import datetime as dt
import json
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CODE, WB = ROOT / "现场分析", ROOT / "工作台"
sys.path.insert(0, str(CODE))
sys.path.insert(0, str(CODE / "_tools"))
import evalset  # noqa: E402
import loopstate  # noqa: E402

TODAY = dt.date.today()
D = lambda n: (TODAY + dt.timedelta(days=n)).isoformat()  # noqa: E731
CFG = {"loop": {"verify": {"fast_days": 7, "slow_weeks": 4, "min_new_reviews": 20, "min_comments": 20, "effective_drop": 0.3}}}


def raw_loop():
    card = {"id": "C-01", "tag": "太薄", "action": "做内容说清楚", "kind": "内容", "title": "把薄讲清楚", "status": "待决定", "demo": False, "why": ["51 人提到"],
            "brief": {"say": ["讲薄"], "show": [], "dont": []}, "do": [{"way": "自己拍", "text": "照着拍"}], "verify": {"slow": {"metric": "评论里提「太薄」的占比"}}}
    demo = {"id": "D-01", "tag": "尺寸", "action": "做内容说清楚", "title": "演示", "status": "已复盘", "demo": True}
    return {"asOf": TODAY.isoformat(), "rows": [{"tag": "太薄", "share": 17.6}], "cards": [demo, card]}


def applied(state, data_dir=None, own=None):
    return loopstate.apply(raw_loop(), state, CFG, data_dir, own)


def card(state, cid="C-01", **kw):
    return next(c for c in applied(state, **kw)["cards"] if c["id"] == cid)


class StateMachineTest(unittest.TestCase):
    def setUp(self):
        self.s = {"ids": {}, "cards": {}, "custom": []}

    def test_ids_are_stable(self):
        a = loopstate.card_id(self.s, "太薄")
        loopstate.card_id(self.s, "不吸水")
        self.assertEqual(loopstate.card_id(self.s, "太薄"), a)                      # 行的顺序变了，编号不跟着跳
        self.assertEqual(sorted(self.s["ids"].values()), ["C-01", "C-02"])

    def test_reopen_archives_last_round(self):
        loopstate.op(self.s, card(self.s), "decide", {"way": "自己拍", "owner": "小王"})
        loopstate.op(self.s, card(self.s), "publish", {"publishedAt": D(-40), "videos": ["7683000100557163790"]})
        loopstate.op(self.s, card(self.s), "review", {"judgement": "有效", "review": "管用"})
        self.assertTrue(loopstate.op(self.s, card(self.s), "reopen", {})[0])
        c = card(self.s)
        self.assertEqual((c["status"], c.get("judgement"), c.get("publishedAt"), c.get("owner")), ("待决定", None, None, "小王"))
        self.assertEqual(self.s["cards"]["C-01"]["past"][0]["judgement"], "有效")                 # 归档，不丢
        self.assertFalse(loopstate.op(self.s, c, "reopen", {})[0])

    def test_decide_needs_way_and_refusal_needs_reason(self):
        self.assertFalse(loopstate.op(self.s, card(self.s), "decide", {})[0])
        self.assertFalse(loopstate.op(self.s, card(self.s), "decide", {"decision": "不做"})[0])
        ok, _ = loopstate.op(self.s, card(self.s), "decide", {"decision": "不做", "note": "产品要下架"})
        self.assertTrue(ok)
        self.assertEqual(card(self.s)["status"], "已复盘")

    def test_full_path_and_order(self):
        self.assertFalse(loopstate.op(self.s, card(self.s), "publish", {})[0])       # 没采纳不能标发出
        self.assertTrue(loopstate.op(self.s, card(self.s), "decide", {"way": "交给达人", "owner": "小王", "planDate": D(3)})[0])
        self.assertFalse(loopstate.op(self.s, card(self.s), "review", {"judgement": "有效"})[0])   # 没发出不能复盘
        self.assertFalse(loopstate.op(self.s, card(self.s), "publish", {"publishedAt": D(2)})[0])  # 发出日期不能在将来
        ok, msg = loopstate.op(self.s, card(self.s), "publish", {"publishedAt": D(0), "videos": ["https://www.tiktok.com/@a/video/7707662881025805581", "乱写的"]})
        self.assertTrue(ok)
        c = card(self.s)
        self.assertEqual((c["status"], c["videoIds"]), ("等验证", ["7707662881025805581"]))
        self.assertFalse(loopstate.op(self.s, c, "review", {"judgement": "无效"})[0])               # 判无效必须写下一步
        self.assertTrue(loopstate.op(self.s, c, "review", {"judgement": "无效", "next": "换实测的拍法"})[0])
        c = card(self.s)
        self.assertEqual((c["status"], c["judgement"]), ("已复盘", "无效"))
        self.assertEqual(len(c["history"]), 3)

    def test_demo_card_is_read_only(self):
        self.assertFalse(loopstate.op(self.s, card(self.s, "D-01"), "note", {"note": "x"})[0])

    def test_adopted_card_survives_recalc(self):
        loopstate.op(self.s, card(self.s), "decide", {"way": "自己拍"})
        loop = raw_loop()
        loop["cards"] = [c for c in loop["cards"] if c["id"] != "C-01"]              # 重算后这张卡不再出
        out = loopstate.apply(loop, self.s, CFG)
        kept = next(c for c in out["cards"] if c["id"] == "C-01")
        self.assertTrue(kept["gone"])
        self.assertEqual((kept["status"], kept["title"]), ("执行中", "把薄讲清楚"))


class StuckTest(unittest.TestCase):
    def setUp(self):
        self.s = {"ids": {}, "cards": {}, "custom": []}

    def test_four_kinds_of_stuck(self):
        self.assertEqual(applied(self.s)["stuck"], [])
        self.s["cards"]["C-01"] = {"status": "执行中", "planDate": D(-2), "decidedAt": D(-9), "snapshot": {}}
        self.assertIn("还没发", applied(self.s)["stuck"][0]["why"][0])
        self.s["cards"]["C-01"] = {"status": "等验证", "publishedAt": D(-12), "videoIds": ["7707662881025805581"], "snapshot": {}}
        self.assertIn("还没看快圈", applied(self.s)["stuck"][0]["why"][0])
        self.s["cards"]["C-01"]["publishedAt"] = D(-30)
        self.assertTrue(any("还没复盘" in w for w in applied(self.s)["stuck"][0]["why"]))
        self.s["cards"]["C-01"] = {"status": "已复盘", "judgement": "无效", "next": "", "snapshot": {}}
        self.assertIn("没写下一步", applied(self.s)["stuck"][0]["why"][0])
        self.s["cards"]["C-01"]["next"] = "改产品"
        self.assertEqual(applied(self.s)["stuck"], [])

    def test_on_time_card_is_not_stuck(self):
        self.s["cards"]["C-01"] = {"status": "执行中", "planDate": D(2), "decidedAt": D(-1), "snapshot": {}}
        out = applied(self.s)
        self.assertEqual(out["stuck"], [])
        self.assertEqual(card(self.s)["due"], {"what": "计划发出", "date": D(2), "late": False})


class SlowReadTest(unittest.TestCase):
    def data(self, before, after):
        """before / after = (评论数, 其中提到「太薄」的条数)，发出日是 30 天前。"""
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / "OWN").mkdir()
        ms = lambda days: int(dt.datetime.combine(TODAY + dt.timedelta(days=days), dt.time(12)).timestamp() * 1000)  # noqa: E731
        revs = [{"t": ms(-50), "tags": ["太薄"] if i < before[1] else []} for i in range(before[0])]
        revs += [{"t": ms(-10), "tags": ["太薄"] if i < after[1] else []} for i in range(after[0])]
        (tmp / "OWN" / "data.json").write_text(json.dumps({"reviews": revs}), encoding="utf-8")
        return tmp

    def read(self, before, after):
        s = {"ids": {}, "cards": {"C-01": {"status": "等验证", "publishedAt": D(-30), "snapshot": {}}}, "custom": []}
        return card(s, data_dir=self.data(before, after), own="OWN")["slowRead"]

    def test_too_few_new_reviews_means_no_verdict(self):
        r = self.read((100, 20), (10, 0))
        self.assertEqual(r["suggest"], "看不出来")
        self.assertEqual((r["before"]["share"], r["after"]["n"]), (20.0, 10))

    def test_drop_of_a_third_is_effective(self):
        self.assertEqual(self.read((100, 20), (50, 5))["suggest"], "有效")            # 20% → 10%

    def test_small_drop_is_not(self):
        self.assertEqual(self.read((100, 20), (50, 9))["suggest"], "无效")            # 20% → 18%


class FastReadTest(unittest.TestCase):
    def test_stats_from_stubbed_tikhub_and_budget(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        os.environ["VOC_LEDGER"] = str(tmp / "台账.jsonl")
        for m in ("fmcli", "tk_stats"):
            sys.modules.pop(m, None)
        import tk_stats
        calls = []

        def fake(path, **kw):
            calls.append(kw["aweme_id"])
            return {"ok": True, "data": {"aweme_detail": {"desc": "x", "statistics": {"play_count": 1200, "digg_count": 30, "comment_count": 4, "share_count": 1, "collect_count": 2}}}}
        out = tk_stats.read(["https://www.tiktok.com/@a/video/7707662881025805581", "不是视频"], call=fake)
        self.assertEqual(calls, ["7707662881025805581"])
        self.assertEqual((out[0]["plays"], out[0]["likes"], out[0]["comments"]), (1200, 30, 4))
        self.assertAlmostEqual(tk_stats.spent(), 0.001)
        tk_stats.BUDGET = 0.001                                                      # 预算用完：不再调，返回要先问人
        out = tk_stats.read(["7707662881025805581"], call=fake)
        self.assertFalse(out[0]["ok"])
        self.assertEqual(len(calls), 1)
        v = loopstate.fast_verdict([{"id": "1", "ok": True, "plays": 1200, "likes": 30, "comments": 4}], {"medianPlays": 600}, loopstate.DEFAULT_VERIFY)
        self.assertIn("高于中位数", v["say"])
        self.assertIn("不下结论", v["say"])                                           # 评论不到 20 条
        os.environ.pop("VOC_LEDGER", None)
        for m in ("fmcli", "tk_stats"):
            sys.modules.pop(m, None)


class EvalTest(unittest.TestCase):
    def line(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / "数据" / "_eval").mkdir(parents=True)
        (tmp / "voc.config.json").write_text(json.dumps({"acceptance": {"eval": {"comment_cat": {"agree_pct": 80}, "review_tags": {"jaccard": 0.6}, "min_reviewed": 4}}}), encoding="utf-8")
        cat = [{"id": f"c{i}", "input": {"text": "t"}, "model": ["买前疑问"], "human": None, "ok": None} for i in range(6)]
        tags = [{"id": f"r{i}", "input": {"text": "t"}, "model": ["太薄", "不吸水"], "human": None, "ok": None} for i in range(4)]
        sets = {"tasks": {"comment_cat": {"options": {"类别": ["买前疑问", "质疑不信", "无关"]}, "items": cat},
                          "review_tags": {"options": {"问题": ["太薄", "不吸水", "会滑"]}, "items": tags}}}
        (tmp / "数据" / "_eval" / "sets.json").write_text(json.dumps(sets, ensure_ascii=False), encoding="utf-8")
        return tmp

    def test_no_verdict_before_enough_reviews_then_pass_or_fail(self):
        ln = self.line()
        row = next(r for r in evalset.score(ln) if r["key"] == "comment_cat")
        self.assertEqual(row["reviewed"], 0)
        self.assertNotIn("pass", row)
        for i in range(3):
            evalset.set_human(ln, "comment_cat", f"c{i}", ["买前疑问"])
        self.assertNotIn("pass", next(r for r in evalset.score(ln) if r["key"] == "comment_cat"))   # 3 条，不到 4 条
        evalset.set_human(ln, "comment_cat", "c3", ["质疑不信"])
        row = next(r for r in evalset.score(ln) if r["key"] == "comment_cat")
        self.assertEqual((row["agreePct"], row["pass"]), (75.0, False))                              # 3/4 一致，验收线 80
        self.assertIn(["多打了「买前疑问」", 1], [list(w) for w in row["wrong"]])

    def test_multi_label_uses_jaccard_and_rejects_unknown_options(self):
        ln = self.line()
        evalset.set_human(ln, "review_tags", "r0", ["太薄", "不吸水"])                # 全对 1.0
        evalset.set_human(ln, "review_tags", "r1", ["太薄"])                          # 1/2
        evalset.set_human(ln, "review_tags", "r2", ["太薄", "不吸水", "会滑"])          # 2/3
        evalset.set_human(ln, "review_tags", "r3", ["不存在的标签"])                   # 词表外的被丢掉 → 人说什么都没有 → 0
        row = next(r for r in evalset.score(ln) if r["key"] == "review_tags")
        self.assertEqual(row["jaccard"], round((1 + 0.5 + 2 / 3 + 0) / 4, 2))
        self.assertFalse(row["pass"])
        self.assertFalse(evalset.set_human(ln, "review_tags", "没有这条", [])[0])


class TopicTest(unittest.TestCase):
    def test_topic_becomes_one_card_only(self):
        s = {"ids": {}, "cards": {}, "custom": []}
        cid, _ = loopstate.add_topic(s, {"topic": "能不能机洗", "n": 3, "kind": "买前疑问", "ex": {"text": "can you wash them?", "zh": "可以洗吗？", "video": "7"}})
        self.assertEqual(cid, "Q-01")
        self.assertEqual(loopstate.add_topic(s, {"topic": "能不能机洗"})[0], "Q-01")
        self.assertEqual(loopstate.add_topic(s, {"topic": ""})[0], None)
        self.assertEqual(len(s["custom"]), 1)


class RealLineTest(unittest.TestCase):
    """浴室地垫线的真实数据：闭环叠加、周报、页面都要出得来。只读，不写品线目录。"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(WB))
        import importlib
        cls.serve = importlib.import_module("serve")
        cls.L = cls.serve.LINES["bathmat"]

    def test_loop_has_status_rules_and_topics(self):
        loop = self.L.loop()
        self.assertEqual(set(loop["byStatus"]), set(loopstate.STATUSES))
        self.assertEqual(sum(loop["byStatus"].values()), len(loop["cards"]))
        self.assertEqual(loop["verifyRules"]["slow_weeks"], 4)
        real = [c for c in loop["cards"] if not c.get("demo")]
        self.assertTrue(all(c["id"][0] in "CQ" for c in real))
        self.assertTrue(loop.get("topics"))

    def test_drafts_carry_no_invented_numbers_or_banned_words(self):
        import re
        for c in self.L.loop()["cards"]:
            d = c.get("draft")
            if not d:
                continue
            facts = json.dumps({k: c.get(k) for k in ("title", "why", "voice", "brief", "refs", "questions", "question")}, ensure_ascii=False)
            bans = [w for x in c["brief"].get("dont", []) for w in re.findall(r"「([^」]{1,12})」", x)]
            for text in d["hooks"] + [b["shot"] + b["line"] for b in d["beats"]]:
                self.assertFalse([b for b in bans if b in text], f"{c['id']} 的起草用了禁用说法：{text}")
                for n in re.findall(r"\d+(?:\.\d+)?", text):
                    self.assertIn(n, facts, f"{c['id']} 的起草带了依据里没有的数字 {n}：{text}")

    def test_new_page_renders_with_data(self):
        html = self.serve.render_page(self.L, page=self.serve.APP)
        self.assertIn('"byStatus"', html)
        self.assertNotIn("/*VOC_DATA*/{}/*/VOC_DATA*/", html)
        for f in ("app.css", "app.js", "app2.js"):
            self.assertTrue((WB / f).exists())
        js = (WB / "app.js").read_text(encoding="utf-8") + (WB / "app2.js").read_text(encoding="utf-8")
        for hook in ("drawToday", "drawVoices", "drawActions", "drawContent", "drawEval", "askAgent", "/api/loop/op", "/api/loop/fast", "/api/eval"):
            self.assertIn(hook, js)

    def test_agent_prompt_states_three_tiers_and_never_original(self):
        sp = self.L.system()
        for must in ("权限三档", "都不做", "对标品", str(self.serve.ORIGINAL)):
            self.assertIn(must, sp)
        skill = (ROOT / "agent" / "voctk" / "SKILL.md").read_text(encoding="utf-8")
        for sec in ("判定规则", "行动卡闭环", "起草内容", "常见追问", "评测", "每周运转", "权限三档"):
            self.assertIn(sec, skill)


if __name__ == "__main__":
    unittest.main()


class SkinTest(unittest.TestCase):
    """2026-12-10 定：页面结构用原来的，视觉用新版。新视觉只能是一层样式，不许碰结构、脚本和数字。"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(WB))
        import importlib
        cls.serve = importlib.import_module("serve")

    def test_skin_only_adds_one_style_block(self):
        import re
        for lid in self.serve.LINES:
            L = self.serve.LINES[lid]
            data = L.page_data()
            old = self.serve.render_page(L, data=data, skin=False)
            new = self.serve.render_page(L, data=data)
            self.assertNotIn('<style id="skin">', old)
            self.assertEqual(new.count('<style id="skin">'), 1)
            self.assertNotIn("fonts.googleapis.com", new)                           # 新视觉只用本机字体
            strip = lambda h: self.serve._WEBFONT.sub("", re.sub(r'\n<style id="skin">.*?</style>', "", h, count=1, flags=re.S))
            self.assertEqual(strip(new), strip(old), lid)                           # 除了那一段样式，页面一字不差

    def test_skin_file_is_plain_css(self):
        import re
        css = self.serve.SKIN.read_text(encoding="utf-8")
        self.assertNotIn("<", css)                                                  # 内联进页面，不能带标签
        self.assertNotIn("@import", css)
        self.assertFalse(re.findall(r"url\((?![\"']?data:)", css))                  # 不拉外网资源
        self.assertEqual(css.count("{"), css.count("}"))

    def test_video_zoom_only_under_new_skin(self):
        """视频放大层写在原页面里，但只在新视觉下生效；旧样子还是原地播放（课件截图是那个样子）。"""
        html = self.serve.PAGE.read_text(encoding="utf-8")
        self.assertIn("const ZOOM=!!document.getElementById('skin')", html)
        self.assertIn("if(ZOOM&&v&&v.id)", html)                                    # 没套新视觉时走原来的 <video controls>
        self.assertIn('<video class="vp ${cls||\'\'}" controls playsinline preload="none"', html)
        for name in ("openZoom", "closeZoom", "stepZoom", "data-zoom", "data-zx"):
            self.assertIn(name, html)
        css = self.serve.SKIN.read_text(encoding="utf-8")
        for sel in (".vz-layer", ".vz-box", ".vz-player", "button.vp"):
            self.assertIn(sel, css)

    def test_card_ops_and_eval_live_in_original_layout(self):
        """2026-12-10：行动卡操作、评测搬进原结构页面。只在新视觉 + 本机打开时出现；导航一项不多。"""
        html = self.serve.PAGE.read_text(encoding="utf-8")
        self.assertIn("const OPS=ZOOM&&!!VLOOP&&", html)
        for op in ("adopt", "no", "publish", "review", "reopen", "note", "fast"):
            self.assertIn(f'data-do="{op}"', html)
        for fn in ("nowBlock", "histBlock", "topicBtn", "drawEvalList"):
            i = html.index(f"function {fn}(")
            self.assertTrue("OPS" in html[i:i + 120] or fn == "drawEvalList", fn)
        self.assertIn("OPS&&EVALS?[['eval','评测']]:[]", html)
        self.assertEqual(html.count('class="nav" data-nav='), 8)

    def test_jobcard_has_architecture_diagram(self):
        card = self.serve.JOBCARD.read_text(encoding="utf-8")
        self.assertIn('<svg class="arch"', card)
        self.assertIn("它是怎么干活的", card)
        self.assertEqual(card.count("<svg"), card.count("</svg>"))

    def test_five_view_page_is_not_skinned(self):
        html = self.serve.render_page(self.serve.LINES["bathmat"], page=self.serve.APP)
        self.assertNotIn('<style id="skin">', html)
        self.assertIn("/app.js", html)


class ClassicKeptTest(unittest.TestCase):
    """经典版页面和浴室地垫线的演示数字要原样留着：2026-12-11（周五）框架课的演示步骤和课件截图是按 /classic 写的。"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(WB))
        import importlib
        cls.serve = importlib.import_module("serve")
        cls.L = cls.serve.LINES["bathmat"]

    def test_classic_page_still_renders_old_layout(self):
        html = self.serve.render_page(self.L)                                       # 不传 page = 原来的页面结构
        self.assertIn("drawLoop", html)
        self.assertNotIn("/app.js", html)
        self.assertIn("location.pathname+'?line='", html)                           # 在 /classic 里切品线不跳到新版

    def test_demo_numbers_unchanged(self):
        d = self.L.detail.build(self.L.own, None, self.L.own)
        self.assertEqual(d["n"], 290)
        self.assertEqual(next(t for t in d["topIssues"] if t["name"] == "太薄、没脚感")["count"], 51)
        cards = {c["id"]: c for c in self.L.loop()["cards"]}
        self.assertEqual([(i, cards[i]["status"]) for i in ("D-01", "D-02", "D-03")], [("D-01", "已复盘"), ("D-02", "等验证"), ("D-03", "执行中")])
        self.assertEqual([i for i in cards if i.startswith("C-")], ["C-01", "C-02", "C-03", "C-04", "C-05"])
        for c in cards.values():                                                    # 原来的做法文字不带起草；起草另存在 withDraft
            self.assertFalse([x for x in c.get("do") or [] if "开头备选" in x["text"]])
