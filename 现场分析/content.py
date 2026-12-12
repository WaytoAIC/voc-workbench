"""内容侧（TikTok）：把 fm_content.py 拉回的带货视频、口播脚本、视频评论算成 content.json，给页面「用户在看什么」用。

用法：python3 现场分析/content.py <品线目录> [--no-llm]
做四件事：
  1. 用户在看什么：每个 TikTok 商品近 90 天的带货视频（成交额 Top10 ∪ 播放 Top10）：播放、成交、是否投流、时长、文案、口播脚本。
     模型读文案 + 脚本，写一句中文「讲了什么」、开头钩子、语言，并从好评词表里挑出这条视频承诺了哪些卖点（只能用词表里的词）。
  2. 看了怎么评论：视频评论区逐条归类（口径文件 content.tags：求链接、买前疑问、质疑…），它回答「看完想不想买」。
  3. 说的和收到的：视频承诺最多的卖点，对上商品评论里说好 / 说不好的人数（同一个需求组里的好评和问题标签）。
  4. 我们和别人：对标品的内容和各竞品的内容放一张表比（条数、播放、成交、投流占比、语言、讲得最多的卖点、评论区）。
另外把每个商品的内容评论汇总写回它的 data.json → contentStage，analyze.py 算旅程时并进「内容触达」这一段。
所有条数、占比由脚本算；模型只写中文意思和归类，归类只能用口径里的词。--no-llm：不调模型，只出数字部分。
"""
import collections
import datetime as dt
import json
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "_tools"))

if len(sys.argv) < 2:
    sys.exit(__doc__)
LINE = pathlib.Path(sys.argv[1])
LINE = LINE if LINE.is_absolute() else (ROOT / LINE).resolve()
DATA, RAW = LINE / "数据", LINE / "数据" / "_content"
os.environ["VOC_CONFIG"], os.environ["VOC_DATA_DIR"] = str(LINE / "voc.config.json"), str(DATA)
import voccfg  # noqa: E402

CFG = voccfg.load(HERE)
NO_LLM = "--no-llm" in sys.argv
OWN = CFG["own"]["asin"].upper()
CT = (CFG.get("content") or {}).get("tags") or {}
POS = [t for t in CFG["tags"]["pos"] if not t.startswith("_") and t not in ("总体满意", "被视频种草", "回购、推荐")]   # 视频能承诺的卖点；「被种草」「回购」是买家的事，不算


def norm_ct(tag):
    """模型常把类名写短（「求链接」），按包含关系对回口径里的类名。"""
    tag = str(tag or "").strip()
    if tag in CT:
        return tag
    for k in CT:
        if tag and (tag in k or k.split("、")[0] in tag):
            return k
    return ""
CACHE = RAW / "_llm_cache.json"


def jload(p, default=None):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def jdump(p, d):
    pathlib.Path(p).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def script_text(vid):
    d = jload(RAW / f"script-{vid}.json")
    if not d or d.get("error"):
        return ""
    lines = []

    def walk(o):
        if isinstance(o, dict):
            t = o.get("text") or o.get("content") or o.get("sentence")
            if isinstance(t, str) and t.strip() and ("start" in "".join(o.keys()).lower() or "time" in "".join(o.keys()).lower() or len(o) <= 4):
                lines.append(t.strip())
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(d)
    out = []
    for x in lines:                      # 去掉连续重复
        if not out or out[-1] != x:
            out.append(x)
    return " ".join(out)[:1500]


def collect():
    prods = {}
    for p in sorted(DATA.glob("*/data.json")):
        d = jload(p, {})
        pr = d.get("product") or {}
        if pr.get("platform") != "tiktok":
            continue
        pid = p.parent.name
        seen, vids = set(), []
        totals = {}
        for field in ("gmv", "play_count"):
            j = jload(RAW / f"videos-{pid}-{field}.json", {})
            totals[field] = j.get("total")
            for v in j.get("videos") or []:
                vid = v.get("video_id")
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                e, c, m = v.get("engagement_metrics") or {}, v.get("product_contribution") or {}, v.get("video_meta") or {}
                cm = jload(RAW / f"comments-{vid}.json", {})
                vids.append({"id": vid, "creator": (v.get("creator") or {}).get("creator_handle", ""), "plays": e.get("play_count") or 0, "likes": e.get("like_count") or 0,
                             "commentCount": e.get("comment_count") or 0, "shares": e.get("share_count") or 0, "gmv": c.get("window_gmv") or 0, "units": c.get("window_units_sold") or 0,
                             "isAd": bool((v.get("traffic_flags") or {}).get("is_ad")), "dur": m.get("duration_seconds"), "caption": (m.get("caption_text") or "").strip()[:600],
                             "url": m.get("tiktok_url", ""), "published": dt.date.fromtimestamp(m["published_at"]).isoformat() if m.get("published_at") else "",
                             "script": script_text(vid), "hasScript": (RAW / f"script-{vid}.json").exists(),
                             "comments": [{"text": x.get("text", ""), "likes": x.get("likes") or 0} for x in (cm.get("comments") or []) if (x.get("text") or "").strip()],
                             "commentsPulled": (RAW / f"comments-{vid}.json").exists()})
        prods[pid] = {"pid": pid, "name": pr.get("name") or pid, "brand": pr.get("brand", ""), "own": pid == OWN, "videoTotal90d": totals.get("gmv") or totals.get("play_count"),
                      "videos": sorted(vids, key=lambda v: -v["gmv"])}
    return prods


# ---------- 模型：只写中文意思和归类 ----------
def ask_json(system, user):
    import llm  # noqa: E402
    ch = llm.channel()
    for _ in range(3):
        text, _u = llm.ask(ch, system, user)
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
        a, b = t.find("{"), t.rfind("}")
        try:
            return json.loads(t[a:b + 1])
        except (ValueError, json.JSONDecodeError):
            continue
    return {}


def label_videos(prods, cache):
    todo = [(pid, v) for pid, p in prods.items() for v in p["videos"] if (v["caption"] or v["script"]) and f"v:{v['id']}" not in cache]
    system = f"""你在帮电商卖家读 TikTok 带货视频。品类背景：{CFG.get('product', '')}
每条视频给你文案（caption）和口播脚本（script，可能为空）。对每条输出：
- zh：一句中文说清这条视频讲了什么、怎么讲的（20–50 字）
- hook：开头用什么抓人（中文 6–16 字，例如「踩上去脚还是湿的？」）；看不出来就写空字符串
- lang：视频主要语言，en / es / 其他
- claims：这条视频向买家承诺了哪些卖点，只能从下面的词里选 0–5 个，原样照抄：
{'、'.join(POS)}
只输出 JSON：{{"items":[{{"i":0,"zh":"讲了什么","hook":"钩子","lang":"en","claims":["卖点"]}},{{"i":1,"zh":"下一条","hook":"","lang":"es","claims":[]}}]}}
每个 i 都要有，不要省略。"""
    for k in range(0, len(todo), 8):
        batch = todo[k:k + 8]
        res = ask_json(system, json.dumps([{"i": i, "caption": v["caption"][:500], "script": v["script"][:900]} for i, (_, v) in enumerate(batch)], ensure_ascii=False))
        for it in res.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("i"), int) and 0 <= it["i"] < len(batch):
                v = batch[it["i"]][1]
                cache[f"v:{v['id']}"] = {"zh": str(it.get("zh") or "")[:120], "hook": str(it.get("hook") or "")[:40], "lang": str(it.get("lang") or "")[:8],
                                         "claims": [c for c in (it.get("claims") or []) if c in POS][:5]}
        jdump(CACHE, cache)


def label_comments(prods, cache):
    rows = [(v["id"], j, c) for p in prods.values() for v in p["videos"] for j, c in enumerate(v["comments"]) if f"c:{v['id']}:{j}" not in cache]
    desc = (CFG.get("content") or {}).get("desc") or {}
    system = f"""你在给 TikTok 带货视频评论区的评论归类。品类背景：{CFG.get('product', '')}
每条评论只能归到下面一类（原样照抄类名）：
{chr(10).join(f'- {t}：{desc.get(t, "")}' for t in CT)}
对每条输出 zh（一句中文意思，评论本来就是中文或只有表情就照写）和 tag。
只输出 JSON：{{"items":[{{"i":0,"zh":"中文意思","tag":"类名"}},{{"i":1,"zh":"下一条","tag":"类名"}}]}}
每个 i 都要有，不要省略。"""
    for k in range(0, len(rows), 40):
        batch = rows[k:k + 40]
        res = ask_json(system, json.dumps([{"i": i, "text": c["text"][:240]} for i, (_, _, c) in enumerate(batch)], ensure_ascii=False))
        for it in res.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("i"), int) and 0 <= it["i"] < len(batch) and norm_ct(it.get("tag")):
                vid, j, _c = batch[it["i"]]
                cache[f"c:{vid}:{j}"] = {"zh": str(it.get("zh") or "")[:100], "tag": norm_ct(it["tag"])}
        jdump(CACHE, cache)


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else None


def main():
    prods = collect()
    if not prods:
        print("这条品线没有 TikTok 商品")
        return
    cache = jload(CACHE, {})
    if not NO_LLM:
        label_videos(prods, cache)
        label_comments(prods, cache)
    groups = (CFG.get("needs") or {}).get("groups") or []
    opp = {t: g["neg"] for g in groups for t in g["pos"]}                      # 卖点 → 同一个需求组里的问题标签（兜底）
    opp.update({k: v for k, v in ((CFG.get("content") or {}).get("opposite") or {}).items() if not k.startswith("_")})   # 口径里写了就用口径的
    pol = {t: p for t, p in CT.items()}
    out_p, all_tags, vs_rows = {}, collections.Counter(), []
    for pid, p in prods.items():
        claims, tags = collections.Counter(), collections.Counter()
        langs = collections.Counter()
        comments = []
        for v in p["videos"]:
            lab = cache.get(f"v:{v['id']}") or {}
            v.update({"zh": lab.get("zh", ""), "hook": lab.get("hook", ""), "lang": lab.get("lang", ""), "claims": lab.get("claims", [])})
            for c in v["claims"]:
                claims[c] += 1
            if v["lang"]:
                langs[v["lang"]] += 1
            for j, c in enumerate(v["comments"]):
                lab = cache.get(f"c:{v['id']}:{j}") or {}
                c.update({"zh": lab.get("zh", ""), "tag": lab.get("tag", "")})
                if c["tag"]:
                    tags[c["tag"]] += 1
                comments.append({**c, "video": v["id"]})
        all_tags.update(tags)
        # 说的和收到的：这款的视频承诺 vs 这款的商品评论
        d = jload(DATA / pid / "data.json", {})
        voccfg.canonicalize(d, CFG)
        U = [r for r in d.get("reviews", []) if not r.get("vine")]
        rc = collections.Counter(t for r in U for t in r.get("tags", []))
        labeled = sum(1 for v in p["videos"] if v["zh"])
        gap = [{"claim": c, "videos": n, "ofVideos": labeled, "good": rc.get(c, 0), "bad": sum(rc.get(x, 0) for x in opp.get(c, [])),
                "badTags": [[x, rc[x]] for x in opp.get(c, []) if rc.get(x)], "reviews": len(U)} for c, n in claims.most_common()]
        good = sum(n for t, n in tags.items() if pol.get(t) == "pos")
        bad = sum(n for t, n in tags.items() if pol.get(t) == "neg")
        talked = sum(n for t, n in tags.items() if pol.get(t) != "skip")
        cs = {"good": good, "bad": bad, "talked": talked, "n": len(comments), "videos": sum(1 for v in p["videos"] if v["comments"]),
              "pos": [[t, n] for t, n in tags.most_common() if pol.get(t) == "pos"], "neg": [[t, n] for t, n in tags.most_common() if pol.get(t) == "neg"]}
        if d:
            raw = jload(DATA / pid / "data.json", {})
            if talked:
                raw["contentStage"] = cs
            else:
                raw.pop("contentStage", None)
            jdump(DATA / pid / "data.json", raw)
        vids = p["videos"]
        summary = {"videos": len(vids), "videoTotal90d": p["videoTotal90d"], "plays": sum(v["plays"] for v in vids), "gmv": round(sum(v["gmv"] for v in vids), 2),
                   "units": sum(v["units"] for v in vids), "adShare": round(sum(1 for v in vids if v["isAd"]) / len(vids) * 100) if vids else None,
                   "medianDur": median([v["dur"] for v in vids]), "langs": dict(langs), "scripts": sum(1 for v in vids if v["script"]),
                   "commentCountPlatform": sum(v["commentCount"] for v in vids), "commentsPulled": len(comments), "topClaims": claims.most_common(4),
                   "commentTags": dict(tags), "askLinkShare": round(tags.get("求链接、想买", 0) / len(comments) * 100) if comments else None}
        out_p[pid] = {"pid": pid, "name": p["name"], "brand": p["brand"], "own": p["own"], "summary": summary, "videos": vids, "gap": gap,
                      "comments": sorted(comments, key=lambda c: -c["likes"])[:60], "contentStage": cs if talked else None}
        vs_rows.append({"pid": pid, "name": p["name"], "own": p["own"], **summary})
    order = sorted(out_p, key=lambda k: (not out_p[k]["own"], -out_p[k]["summary"]["gmv"]))
    nvid = sum(out_p[k]["summary"]["videos"] for k in order)
    ncom = sum(out_p[k]["summary"]["commentsPulled"] for k in order)
    jdump(DATA / "content.json", {
        "asOf": dt.date.today().isoformat(), "window": "近 90 天",
        "source": "带货视频和口播脚本：FastMoss；视频评论区：TikHub（每条视频第一页，最多 30 条）",
        "note": f"共 {nvid} 条带货视频、{ncom} 条视频评论。带货视频评论区普遍冷清（投流视频尤其），内容评论的条数远少于商品评论，占比只看方向。",
        "labeled": not NO_LLM or bool(cache), "tags": list(CT), "tagPolarity": CT, "commentTags": dict(all_tags),
        "order": order, "products": out_p, "vs": sorted(vs_rows, key=lambda r: (not r["own"], -r["gmv"]))})
    print(f"content.json：{len(out_p)} 个商品，视频 {nvid} 条（有脚本 {sum(out_p[k]['summary']['scripts'] for k in order)}），内容评论 {ncom} 条，归类 {dict(all_tags)}")


if __name__ == "__main__":
    main()
