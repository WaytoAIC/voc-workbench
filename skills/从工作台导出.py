# -*- coding: utf-8 -*-
"""把工作台一条品线的数据导成「评论闭环」skill 用的格式：做示例、对答案都用它。

用法：python3 skills/从工作台导出.py 品线/浴室地垫 skills/评论闭环/示例/地垫 [--学员版]
学员版：亚马逊商品名换成代号（和学员包 01_VOC差评 用的同一套），说明里不提工作台。
只读工作台，不改它。评论里的 @账号 会去掉；标签是工作台打好的，没有附原话。
导完自动跑一次 decide。tests/test_skill_pack.py 拿它和工作台的 loop.json 对：同一批评论，两边判出来的「用什么接」必须一样。
"""
import datetime as dt
import hashlib
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACK = ROOT / "skills" / "评论闭环"
STANCE = {"质疑不信": "质疑", "买前疑问": "提问", "已买说好": "说好", "已买说差": "说差"}


def ckey(t):
    return hashlib.sha1((t or "").encode("utf-8")).hexdigest()[:10]


CODE = {"B0CFGYFCYL": "雪尼尔绒毛地垫A", "B0CGDLK8JY": "超薄橡胶底地垫B", "B0FN778M4B": "硅藻土硬地垫C"}


def export(line, out, student=False):
    line, out = pathlib.Path(line), pathlib.Path(out)
    line = line if line.is_absolute() else ROOT / line
    D, J = line / "数据", lambda p, d=None: json.loads(p.read_text(encoding="utf-8")) if p.exists() else d
    cfg = J(line / "voc.config.json")
    T, opp = cfg["tags"], {k: v for k, v in cfg["content"]["opposite"].items() if k[0] != "_"}
    alias = {}
    for k, v in T["alias"].items():
        if k[0] != "_":
            alias.setdefault(v, []).append(k)
    vocab = {"_说明": ("" if student else "从工作台的口径导出来的。") + "自己写词表照这个格式。性质：期望 = 产品没毛病、买家想的不一样；产品 = 真做不到；服务 = 和产品无关。反面卖点 = 视频要是讲了它，就是在和这条抱怨唱反调。",
             "品类": line.name, "背景": cfg["product"], "人确认": "讲师示例",
             "问题": {t: {"性质": cfg["loop"]["nature"].get(t, "产品"), "环节": s, "反面卖点": [p for p, ns in opp.items() if t in ns and p in T["pos"]], "也叫": alias.get(t, [])} for t, s in T["neg"].items() if t[0] != "_"},
             "好评": {t: {"环节": s, "视频能讲": t not in ("总体满意", "被视频种草", "回购、推荐"), "也叫": alias.get(t, [])} for t, s in T["pos"].items() if t[0] != "_"}}
    goods, rows, lab, n = {}, [], {}, 0
    own = cfg["own"]["asin"]
    names = {}

    def put(r, x):
        nonlocal n
        n += 1
        r["id"] = "r%05d" % n
        rows.append(r)
        if x:
            lab[r["id"]] = x
    for pid in [own] + cfg["competitors"]:
        d = J(D / pid / "data.json")
        if not d:
            continue
        name = student and CODE.get(pid) or d["product"].get("name") or pid
        names[pid] = name
        goods[name] = {"平台": "TikTok" if d["product"].get("platform") == "tiktok" else "亚马逊", "角色": "自己" if pid == own else "竞品", "没写字": 0}
        for r in d["reviews"]:
            if not r.get("vine"):
                put({"商品": name, "来源": "商品评论", "星": r["star"], "日期": dt.date.fromtimestamp(r["t"] / 1000).isoformat() if r.get("t") else "", "款式": (r.get("sku") or "")[:60], "原文": re.sub(r"@\w+", "@", r["en"])},
                    {"意思": r.get("zh", ""), "标签": {t: "" for t in r["tags"]}} if r.get("tags") else None)
    cache, hot, content = J(D / "_content" / "_llm_cache.json", {}), J(D / "_content" / "hot_videos.json", {}).get("videos") or {}, J(D / "content.json", {"products": {}})
    vids = [(v["id"], "品类爆款", v.get("comments") or [], "h") for v in hot.values() if (cache.get("h:" + v["id"]) or {}).get("rel")]
    for p in content["products"].values():
        by = {}
        for c in p["comments"]:
            by.setdefault(c["video"], []).append(c)
        vids += [(v, p["name"], cs, "c") for v, cs in by.items()]
    for vid, name, cs, kind in vids:
        for c in sorted(cs, key=lambda c: -(c.get("likes") or 0))[:60]:
            k = "%s:%s" % (vid, ckey(c["text"]))
            tag = (cache.get("hc:" + k) or {}).get("tag") if kind == "h" else c.get("tag")
            th = (cache.get(("ht:" if kind == "h" else "ct:") + k) or {}).get("thing")
            if tag in STANCE and th:
                put({"商品": name, "来源": "视频评论", "星": None, "日期": "", "款式": "", "原文": re.sub(r"@\w+", "@", c["text"]), "视频": vid, "赞": c.get("likes") or 0},
                    {"意思": (cache.get("hc:" + k) or {}).get("zh") or c.get("zh", ""), "标签": {th: ""}, "态度": STANCE[tag]})
                goods.setdefault(name, {"平台": "TikTok", "角色": "竞品", "没写字": 0})
    videos = [{"id": v["id"], "商品": p["name"], "文案": (v.get("caption") or "")[:300], "播放": v["plays"], "链接": v["url"], "讲了": v.get("claims", [])} for p in content["products"].values() for v in p["videos"]]
    own_name = names[own]
    for p in content["products"].values():                     # 内容侧的商品名和评论侧对齐
        if p.get("own"):
            for x in videos + rows:
                if x["商品"] == p["name"]:
                    x["商品"] = own_name
            if p["name"] != own_name:
                goods.pop(p["name"], None)
    out.mkdir(parents=True, exist_ok=True)
    for f in ("loop_state.json", "起草.json", "行动卡.json"):
        (out / f).unlink(missing_ok=True) if (out / f).exists() else None
    W = lambda name, x: (out / name).write_text(json.dumps(x, ensure_ascii=False, indent=1), encoding="utf-8")
    W("评论.json", {"商品": goods, "评论": rows}), W("词表.json", vocab), W("归类.json", lab), W("视频.json", videos)
    run = lambda: subprocess.run([sys.executable, str(PACK / "voc.py"), "decide", str(out)], capture_output=True, text=True, encoding="utf-8")
    r = run()
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    by_tag = {c["tag"]: c for c in J(D / "loop.json")["cards"]}
    drafts = {}
    for k in J(out / "行动卡.json")["行动卡"]:
        w = by_tag.get(k["tag"])
        if w:
            b, g = w["brief"], w.get("draft") or {}
            drafts[k["id"]] = {"标题": w["title"], "要讲": b["say"], "必须拍到": b["show"], "不要": b["dont"], "产品要查": [b["product"]] if b.get("product") else [],
                               "开头": g.get("hooks", []), "镜头": [{"拍": x["shot"], "说": x["line"]} for x in g.get("beats", [])], "配文": g.get("caption", "")}
    W("起草.json", drafts)
    return run().stdout


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    if len(a) != 2:
        sys.exit(__doc__)
    print(export(a[0], a[1], "--学员版" in sys.argv))
