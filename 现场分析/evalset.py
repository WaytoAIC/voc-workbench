"""模型归类的评测：抽样 → 人复核 → 算模型和人一致的程度，对验收线。

用法：python3 现场分析/evalset.py build <品线目录> [--force]     # 抽样建评测集（已有就不重抽，--force 才重建；人复核过的会保留）
      python3 现场分析/evalset.py score <品线目录>               # 打印每项的复核进度和得分
评测集存 <数据目录>/_eval/sets.json。五项，都是这套工作台里模型在做的归类：
  review_tags    商品评论打的标签（多选）       按平台和星级分层抽 50 条
  video_form     视频的内容形式（单选）         抽 40 条
  video_claims   视频承诺的卖点（多选）         同上 40 条
  comment_cat    视频评论的类别（单选）         每类尽量抽够，共 60 条
  comment_thing  视频评论说的是哪件事（单选）   抽 40 条
人在页面「评测」里逐条看：模型标得对就点对，不对就改成对的。没人复核过的不算分。
多选看 Jaccard（交集 ÷ 并集）和完全一致率，单选看一致率；验收线在口径 acceptance.eval。复核不到 min_reviewed 条的只报进度，不下结论。
"""
import collections
import hashlib
import json
import os
import pathlib
import random
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

TASKS = [("review_tags", "商品评论的标签", True), ("video_form", "视频的内容形式", False), ("video_claims", "视频承诺的卖点", True),
         ("comment_cat", "视频评论的类别", False), ("comment_thing", "视频评论说的是哪件事", False)]


def jload(p, default=None):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def ckey(t):
    return hashlib.sha1((t or "").encode("utf-8")).hexdigest()[:10]


def paths(line):
    line = pathlib.Path(line)
    line = line if line.is_absolute() else (ROOT / line).resolve()
    return line, line / "数据", line / "数据" / "_eval" / "sets.json"


def build(line, force=False):
    line, DATA, out = paths(line)
    cfg = json.loads((line / "voc.config.json").read_text(encoding="utf-8"))
    old = jload(out, {}) if not force else {}
    if old.get("tasks") and not force:
        return old
    rnd = random.Random(20261210)
    neg = [t for t in cfg["tags"]["neg"] if not t.startswith("_")]
    pos = [t for t in cfg["tags"]["pos"] if not t.startswith("_")]
    ct = list(((cfg.get("content") or {}).get("tags") or {}))
    forms = [k for k in ((cfg.get("content") or {}).get("forms") or {}) if not k.startswith("_")]
    claims = [t for t in pos if t not in ("总体满意", "被视频种草", "回购、推荐")]
    things = [t for t in neg + pos if t not in ("总体满意", "总体不满", "被视频种草", "回购、推荐")]
    cache = jload(DATA / "_content" / "_llm_cache.json", {})
    tasks = {}
    # 1 商品评论标签：按平台 × 好评差评分层
    pool = collections.defaultdict(list)
    for p in sorted(DATA.glob("*/data.json")):
        d = jload(p, {})
        plat = (d.get("product") or {}).get("platform") or "amazon"
        for r in d.get("reviews", []):
            if r.get("tagger") and len((r.get("en") or "").split()) >= 4:
                pool[(plat, r["star"] <= 3)].append({"id": f"{p.parent.name}:{r.get('rid') or ckey(r['en'])}", "input": {"text": r["en"], "zh": r.get("zh", ""), "meta": f"{'TikTok 商品卡' if plat == 'tiktok' else '亚马逊'} · {r['star']} 星"},
                                                     "model": list(r.get("tags") or [])})
    items = []
    for k in sorted(pool):
        items += rnd.sample(pool[k], min(len(pool[k]), 13))
    tasks["review_tags"] = {"options": {"问题": neg, "好评": pos}, "items": items[:50]}
    # 2/3 视频形式和卖点
    vids = []
    hot = jload(DATA / "_content" / "hot_videos.json", {}).get("videos") or {}
    for v in hot.values():
        lab = cache.get(f"h:{v['id']}") or {}
        if lab.get("rel") and lab.get("form"):
            vids.append({"id": v["id"], "input": {"text": v.get("desc", "")[:400], "script": (v.get("script") or "")[:500], "zh": lab.get("zh", ""), "meta": f"品类爆款 · {v.get('plays', 0):,} 播放", "video": v["id"], "url": v.get("url")},
                         "form": lab["form"], "claims": lab.get("claims", [])})
    content = jload(DATA / "content.json", {})
    for p in (content.get("products") or {}).values():
        for v in p["videos"]:
            fl = cache.get(f"vf:{v['id']}") or {}
            if fl.get("form"):
                vids.append({"id": v["id"], "input": {"text": v.get("caption", "")[:400], "script": "", "zh": v.get("zh", ""), "meta": f"{p['name']} 的带货视频", "video": v["id"], "url": v.get("url")},
                             "form": fl["form"], "claims": v.get("claims", [])})
    pick = rnd.sample(vids, min(len(vids), 40))
    tasks["video_form"] = {"options": {"形式": forms}, "items": [{"id": v["id"], "input": v["input"], "model": [v["form"]]} for v in pick]}
    tasks["video_claims"] = {"options": {"卖点": claims}, "items": [{"id": v["id"], "input": v["input"], "model": list(v["claims"])} for v in pick]}
    # 4/5 视频评论
    by_cat, with_thing = collections.defaultdict(list), []
    for v in hot.values():
        for c in v.get("comments") or []:
            cl = cache.get(f"hc:{v['id']}:{ckey(c['text'])}") or {}
            if not cl.get("tag"):
                continue
            it = {"id": f"{v['id']}:{ckey(c['text'])}", "input": {"text": c["text"], "zh": cl.get("zh", ""), "meta": f"视频评论 · 赞 {c.get('likes') or 0}", "video": v["id"]}}
            by_cat[cl["tag"]].append({**it, "model": [cl["tag"]]})
            th = cache.get(f"ht:{v['id']}:{ckey(c['text'])}")
            if th is not None:
                with_thing.append({**it, "model": [th["thing"]] if th.get("thing") else []})
    items = []
    for k in ct:
        items += rnd.sample(by_cat[k], min(len(by_cat[k]), max(6, 60 // max(1, len(ct)))))
    tasks["comment_cat"] = {"options": {"类别": ct}, "items": items[:60]}
    tasks["comment_thing"] = {"options": {"说的是": things, "都不是": ["（都不是）"]}, "items": rnd.sample(with_thing, min(len(with_thing), 40))}
    prev = {(t, i["id"]): i for t, v in (jload(out, {}).get("tasks") or {}).items() for i in v.get("items", []) if i.get("human") is not None}
    for t, v in tasks.items():
        for i in v["items"]:
            i["human"], i["ok"] = None, None
            if (t, i["id"]) in prev:                              # 重建时保留人已经复核过的
                i["human"], i["ok"] = prev[(t, i["id"])]["human"], prev[(t, i["id"])].get("ok")
    res = {"builtAt": __import__("datetime").date.today().isoformat(), "tasks": tasks}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def norm(xs):
    return sorted(x for x in (xs or []) if x and x != "（都不是）")


def score(line, sets=None):
    line, DATA, out = paths(line)
    cfg = json.loads((line / "voc.config.json").read_text(encoding="utf-8"))
    acc = ((cfg.get("acceptance") or {}).get("eval") or {})
    sets = sets or jload(out, {})
    res = []
    for key, name, multi in TASKS:
        t = (sets.get("tasks") or {}).get(key)
        if not t:
            continue
        done = [i for i in t["items"] if i.get("human") is not None]
        row = {"key": key, "name": name, "multi": multi, "total": len(t["items"]), "reviewed": len(done), "line": acc.get(key) or {}, "min": acc.get("min_reviewed", 30)}
        if done:
            agree = sum(1 for i in done if norm(i["human"]) == norm(i["model"]))
            row["agreePct"] = round(agree / len(done) * 100, 1)
            if multi:
                js = []
                for i in done:
                    a, b = set(norm(i["human"])), set(norm(i["model"]))
                    js.append(1.0 if not a and not b else len(a & b) / len(a | b))
                row["jaccard"] = round(sum(js) / len(js), 2)
            wrong = collections.Counter()
            for i in done:
                for x in set(norm(i["model"])) - set(norm(i["human"])):
                    wrong[f"多打了「{x}」"] += 1
                for x in set(norm(i["human"])) - set(norm(i["model"])):
                    wrong[f"漏了「{x}」"] += 1
            row["wrong"] = wrong.most_common(5)
            if len(done) >= row["min"]:
                ln = row["line"]
                row["pass"] = (row.get("jaccard", 0) >= ln["jaccard"]) if "jaccard" in ln else (row["agreePct"] >= ln.get("agree_pct", 0))
        res.append(row)
    return res


def set_human(line, task, item_id, human):
    """页面上人点了「对」或改了答案：human = 模型原答案（点对）或人改的答案。"""
    line, DATA, out = paths(line)
    sets = jload(out, {})
    t = (sets.get("tasks") or {}).get(task)
    if not t:
        return False, "没有这项评测"
    allowed = {x for g in t["options"].values() for x in g}
    it = next((i for i in t["items"] if i["id"] == item_id), None)
    if not it:
        return False, "没有这条"
    human = [h for h in (human or []) if h in allowed]
    it["human"] = norm(human)
    it["ok"] = norm(human) == norm(it["model"])
    out.write_text(json.dumps(sets, ensure_ascii=False, indent=1), encoding="utf-8")
    return True, "记下了"


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("build", "score"):
        sys.exit(__doc__)
    if sys.argv[1] == "build":
        r = build(sys.argv[2], "--force" in sys.argv)
        print("评测集：" + "，".join(f"{k} {len(v['items'])} 条" for k, v in r["tasks"].items()))
    for row in score(sys.argv[2]):
        ln = row["line"]
        print(f"  {row['name']}：复核 {row['reviewed']}/{row['total']}" + (f"，一致率 {row['agreePct']}%" + (f"，Jaccard {row['jaccard']}" if "jaccard" in row else "") if row["reviewed"] else "")
              + (f"，验收线 {ln}，{'过线' if row.get('pass') else '没过线'}" if "pass" in row else f"（复核满 {row['min']} 条才下结论）"))
