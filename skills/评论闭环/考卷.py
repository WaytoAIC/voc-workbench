# -*- coding: utf-8 -*-
"""改了 口径.json 或 voc.py 以后跑一遍：python 考卷.py。在临时文件夹里跑，不碰 结果/ 和 示例/。"""
import csv
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import voc  # noqa: E402

bad = []


def ask(name, ok, got=""):
    print(("对  " if ok else "错  ") + name + ("" if ok else "   得到：%s" % (got,)))
    if not ok:
        bad.append(name)


def rules():
    R = voc.rule()
    N = lambda *a: voc.judge_neg(*a, R)
    P = lambda *a: voc.judge_pos(*a, R)
    for name, got, want in [
        ("服务类的，再多人说也是客服的事", N("服务", True, 5, 30, 5), "客服履约"), ("期望类的，比竞品差也先说清楚", N("期望", True, 0, 17.6, 7.1), "做内容说清楚"),
        ("产品类、比竞品差、视频在唱反调", N("产品", True, 3, 11, 3.9), "内容降调 + 改产品"), ("产品类、比竞品差、视频没讲", N("产品", True, 0, 11, 3.9), "改产品"),
        ("产品类、竞品差得多", N("产品", False, 0, 2, 6), "做内容对打"), ("产品类、差不多", N("产品", False, 0, 4.5, 5.2), "先观察"), ("产品类、没有竞品", N("产品", False, 0, 30, None), "先补竞品评论"),
        ("好评、说反话的不比夸的少", P(20, 20, 5, 10, True), "有争议，先别主推"), ("好评、视频没怎么讲", P(20, 2, 1, 10, True), "做内容放大"), ("好评、在讲、有人不认", P(20, 8, 6, 10, True), "讲了，但有人不认"),
        ("好评、在讲、都认", P(20, 2, 6, 10, True), "站得住，继续讲"), ("好评、没给视频", P(20, 2, 0, 0, True), "先看视频讲没讲"), ("回购这种视频讲不了的", P(20, 0, 0, 10, False), "站得住，继续讲")]:
        ask(name + " → " + want, got == want, got)


def flow():
    tmp = tempfile.mkdtemp(prefix="voc-kaojuan-")
    try:
        work = os.path.join(tmp, "包")
        shutil.copytree(HERE, work, ignore=shutil.ignore_patterns("结果", "示例", "__pycache__"))
        c = os.path.join(work, "结果", "测")

        def run(*a):
            p = subprocess.run([sys.executable, os.path.join(work, "voc.py")] + list(a), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            return p.returncode, p.stdout.decode("utf-8", "replace")
        J = lambda n: json.load(open(os.path.join(c, n), encoding="utf-8"))
        day = lambda k: (dt.date.today() - dt.timedelta(days=k)).isoformat()
        rows = [["Mine mat", 2, day(80 - i), "It’s so thin, I can feel the floor %d" % i] for i in range(12)] + [["Mine mat", 5, day(80 - i), "Dries fast every time %d" % i] for i in range(28)] + \
               [["Mine mat", 5, day(20 - i % 18), "Dries fast, love it number %d" % i] for i in range(24)] + [["Other mat", 5, day(40), "Dries fast here too %d" % i] for i in range(20)] + [["Mine mat", 1, day(3), ""]]
        f = os.path.join(tmp, "评论.csv")
        with open(f, "w", encoding="gb18030", newline="") as h:                         # 学员常见：Excel 存出来的 GBK
            w = csv.writer(h)
            w.writerow(["商品", "星级", "日期", "评论原文"])
            w.writerows(rows)
        code, out = run("new", "--case", "测", "--file", f, "--own", "mine")
        ask("GBK 的表能读，只打星的不进分析", code == 0 and len(J("评论.json")["评论"]) == 84 and J("评论.json")["商品"]["Mine mat"]["没写字"] == 1, out)
        run("new", "--case", "测", "--file", f, "--own", "mine")
        ask("同一份再收一次，不重复进", len(J("评论.json")["评论"]) == 84)
        out = run("new", "--case", "测", "--file", f, "--own", "other")[1]
        ask("换一个自己的商品，原来那个变回竞品；评论太少会提醒", J("评论.json")["商品"]["Mine mat"]["角色"] == "竞品" and "只有 20 条" in out, out)
        run("new", "--case", "测", "--file", f, "--own", "mine")
        V = {"人确认": "", "问题": {"太薄": {"性质": "期望", "环节": "", "反面卖点": [], "也叫": []}, "不吸水": {"性质": "产品", "环节": "", "反面卖点": ["干得快"], "也叫": []}, "没收到": {"性质": "服务", "环节": ""}},
             "好评": {"干得快": {"环节": "", "也叫": ["快干"]}, "好看": {"环节": ""}, "好洗": {"环节": ""}}}
        json.dump(V, open(os.path.join(c, "词表.json"), "w", encoding="utf-8"), ensure_ascii=False)
        ask("性质没人确认，不给往下走", run("batch", "结果/测")[0] == 2)
        run("vocab", "结果/测", "--confirm", "考官")
        run("batch", "结果/测")
        b = json.load(open(os.path.join(c, "待归类", "批001.json"), encoding="utf-8"))
        ask("一批 40 条，自己的排前面", len(b["评论"]) == 40 and "thin" in b["评论"][0]["原文"], len(b["评论"]))
        ids = J("评论.json")["评论"]
        ans = {r["id"]: {"意思": "太薄", "标签": {"太薄": "it's so thin"}} if "thin" in r["原文"] else {"意思": "干得快", "标签": {"快干": "Dries fast"}} for r in ids}
        k1, k2, k3 = ids[0]["id"], ids[1]["id"], ids[2]["id"]
        ans[k1] = {"意思": "太薄", "标签": {"太薄": "paper thin and useless"}}                          # 编的原话
        ans[k2] = {"意思": "太薄", "标签": {"质量差": "so thin"}}                                     # 词表外
        ans[k3] = {"意思": "", "标签": {"太薄": "so thin"}}                                          # 没写意思
        os.makedirs(os.path.join(c, "归好"), exist_ok=True)
        json.dump(ans, open(os.path.join(c, "归好", "批001.json"), "w", encoding="utf-8"), ensure_ascii=False)
        out = run("check", "结果/测")[1]
        G = J("归类.json")
        ask("编的原话、词表外的、没写意思的，三条都退回", not {k1, k2, k3} & set(G) and len(G) == 81 and "paper thin" in out, out)
        ask("别名换成正式的词", any("干得快" in x["标签"] for x in G.values()) and not any("快干" in x["标签"] for x in G.values()))
        run("batch", "结果/测")
        odd = next(r["id"] for r in ids if r["商品"] == "Other mat")
        json.dump(dict({k: {"意思": "太薄", "标签": {"太薄": "so thin"}} for k in (k1, k2, k3)}, **{odd: {"意思": "说的是别的商品", "无关": True, "标签": {}}}), open(os.path.join(c, "归好", "批001.json"), "w", encoding="utf-16"), ensure_ascii=False)
        ask("Windows 上存成 UTF-16 的也能收", "收下 4 条" in run("check", "结果/测")[1])
        code, out = run("decide", "结果/测")
        T = {r["声音"]: r for r in J("行动卡.json")["行动表"]}
        ask("12 人说太薄，占 64 条的 18.8%，竞品按 0 算", (T["太薄"]["人数"], T["太薄"]["占比"], T["太薄"]["竞品平均"]) == (12, 18.8, 0.0), T.get("太薄"))
        ask("无关的收下，但不进统计", J("归类.json")[odd].get("无关") and J("行动卡.json")["说明"]["竞品"]["Other mat"] == 19 and "去掉了 1 条无关" in out, out)
        ask("缺视频照实说", "没有自己的带货视频" in out, out)
        json.dump({"C-01": {"标题": "薄是故意的", "要讲": ["说清是薄垫"], "必须拍到": ["硬币比厚度"], "不要": ["别说「柔软」"], "开头": ["踩上去柔软吗", "只有 18 毫米厚", "脚能感觉到地板"], "镜头": [{"拍": "捏起一角，量出［实测］毫米", "说": ""}]}},
                  open(os.path.join(c, "起草.json"), "w", encoding="utf-8"), ensure_ascii=False)
        out = run("decide", "结果/测")[1]
        K = J("行动卡.json")["行动卡"][0]
        ask("起草里编的数字、自己说不要的词，整句丢掉", K["draft"]["开头"] == ["脚能感觉到地板"] and len(K["draft"]["镜头"]) == 1, K["draft"])
        ask("不做不写理由，不收", run("card", "结果/测", "C-01", "不做")[0] == 2)
        ask("没采纳就标发出，不收", run("card", "结果/测", "C-01", "发出")[0] == 2)
        run("card", "结果/测", "C-01", "采纳", "--way", "自己拍", "--owner", "小李")
        code, out = run("card", "结果/测", "C-01", "发出", "--date", day(30), "--video", "https://www.tiktok.com/@x/video/7674067444755025166")
        ask("采纳再发出，能走通", code == 0, out)
        out = run("status", "结果/测")[1]
        ask("慢圈真算：发出后 24 条里 0 条再提太薄 → 有效", "现在按规则算：有效" in out and "24 条里 0 条" in out, out)
        ask("过了 4 周没复盘，算卡住", "过了慢圈时间还没复盘" in out, out)
        ask("判无效不写下一步，不收", run("card", "结果/测", "C-01", "复盘", "--judge", "无效", "--note", "没用")[0] == 2)
        run("card", "结果/测", "C-01", "复盘", "--judge", "有效", "--note", "硬币比厚度管用")
        ask("有效的做法留下来", "硬币比厚度管用" in open(os.path.join(c, "固定做法.md"), encoding="utf-8").read())
        run("decide", "结果/测")
        ask("重算冲不掉人的决定", J("行动卡.json")["行动卡"][0]["status"] == "已复盘")
        run("sample", "结果/测")
        rs = list(csv.DictReader(open(os.path.join(c, "抽查.csv"), encoding="utf-8-sig", newline="")))
        ask("抽 40 条，填之前不给分", len(rs) == 40 and run("score", "结果/测")[0] == 2)
        for i, r in enumerate(rs):
            r["对不对"], r["应该是"] = ("错", "好看；太薄") if i == 0 else ("对", "")
        with open(os.path.join(c, "抽查.csv"), "w", encoding="gb18030", errors="replace", newline="") as h:
            w = csv.DictWriter(h, rs[0].keys())
            w.writeheader()
            w.writerows(rs)
        out = run("score", "结果/测")[1]
        ask("Excel 存回来的 GBK 能读，39 条全对 1 条半对 → 过线", "过线" in out and J("抽查结果.json")["复核"] == 40 and J("抽查结果.json")["过线"], out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


rules()
flow()
print("\n%s" % ("全对。" if not bad else "错了 %d 题：%s" % (len(bad), "；".join(bad))))
sys.exit(1 if bad else 0)
