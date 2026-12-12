"""TikTok 的 VOC 闭环：把声音对应到行动，出内容行动卡；顺带把品类爆款内容算成 hot.json。

用法：python3 现场分析/loop.py <品线目录> [--no-llm]
两种声音都算：商品卡评论（对标品的）和视频评论（品类爆款 + 对标品和竞品带货视频的评论区，按「说的是哪件事」对到同一套词上）。
读：每个产品的 data.json（calc / journey 已算好）、content.json（对标品和竞品的带货视频）、_content/hot_videos.json（品类爆款，tk_hot.py 拉的）、
    口径 voc.config.json 的 loop 段（每个问题的性质、行动种类、内容怎么拍）、loop_demo.json（演示用的在跑行动卡，_demo/build_loop_demo.py 造的）
写：数据/hot.json   什么内容火、火的内容下面用户怎么反馈、火的是不是卖的
    数据/loop.json  声音 → 用哪种行动接（一行一个声音）、行动卡（内容卡带：讲什么 / 必须拍到 / 别说什么 / 参考视频 / 三种做法 / 两圈验证）、评论区常问的问题
判定规则（全部由脚本算，口径在 loop.nature / loop.thresholds）：
  问题 · 性质=服务                         → 客服履约
  问题 · 性质=期望                         → 做内容说清楚
  问题 · 性质=产品 · 比竞品差 · 视频在讲反面 → 内容降调 + 改产品
  问题 · 性质=产品 · 比竞品差               → 改产品
  问题 · 性质=产品 · 竞品比我们差得多        → 做内容对打
  好评 · 说反话的人不比夸的人少             → 有争议，先别主推
  好评 · 视频讲得少（不到三分之一的视频）     → 做内容放大
  好评 · 视频在讲、买家也认                 → 站得住，继续讲
模型只做三件事：给视频写中文意思 / 钩子 / 形式 / 卖点，给评论归类，给提问写问的是什么。--no-llm 时这些留空，数字照出。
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
import loopstate  # noqa: E402

CFG = voccfg.load(HERE)
NO_LLM = "--no-llm" in sys.argv
OWN = CFG["own"]["asin"].upper()
LP = CFG.get("loop") or {}
CT = (CFG.get("content") or {}).get("tags") or {}
FORMS = {k: v for k, v in ((CFG.get("content") or {}).get("forms") or {}).items() if not k.startswith("_")}
NEG = {t: s for t, s in CFG["tags"]["neg"].items() if not t.startswith("_")}
POS = {t: s for t, s in CFG["tags"]["pos"].items() if not t.startswith("_")}
CLAIMS = [t for t in POS if t not in ("总体满意", "被视频种草", "回购、推荐")]
OPP = {k: v for k, v in ((CFG.get("content") or {}).get("opposite") or {}).items() if not k.startswith("_")}      # 卖点 → 对着干的问题
REV = collections.defaultdict(list)                                                                             # 问题 → 相关卖点
for _c, _ns in OPP.items():
    for _n in _ns:
        REV[_n].append(_c)
TH = LP.get("thresholds") or {}
CACHE = RAW / "_llm_cache.json"
FRAMELAB = "http://127.0.0.1:8791/"


def jload(p, default=None):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def jdump(p, d):
    pathlib.Path(p).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else None


def norm_ct(tag):
    tag = str(tag or "").strip()
    if tag in CT:
        return tag
    for k in CT:
        if tag and (tag in k or k.split("、")[0] in tag):
            return k
    return ""


def ckey(text):
    import hashlib
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:10]


def norm_form(f):
    f = str(f or "").strip()
    if f in FORMS:
        return f
    return next((k for k in FORMS if f and (f in k or k in f)), "其他" if f else "")


# ---------- 模型 ----------
def pmap(fn, items, workers=2):
    """分批并行调模型（智谱订阅通道并发超过 2 会限流）。"""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items))


def ask_json(system, user):
    import llm  # noqa: E402
    ch = llm.channel()
    for _ in range(3):
        try:
            text, _u = llm.ask(ch, system, user)
        except Exception:
            continue
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
        a, b = t.find("{"), t.rfind("}")
        try:
            return json.loads(t[a:b + 1])
        except (ValueError, json.JSONDecodeError):
            continue
    return {}


def label_videos(vids, cache, key):
    """vids: [{id, desc/caption, script}]。写 cache[f"{key}:{id}"] = {zh, hook, form, lang, claims, rel, sells}。"""
    todo = [v for v in vids if f"{key}:{v['id']}" not in cache]
    system = f"""你在帮电商卖家读 TikTok 视频。品类背景：{CFG.get('product', '')}
每条给你文案（desc）和口播字幕（script，可能为空）。对每条输出：
- rel：这条视频是不是在讲这个品类的东西（浴室 / 浴缸 / 门口地垫这类），true / false。只是标签蹭到、内容无关的写 false
- zh：一句中文说清这条视频讲了什么、怎么讲的（20–50 字）
- hook：开头用什么抓人（中文 6–16 字）；看不出来写空字符串
- form：内容形式，只能从这里选一个，原样照抄：{' / '.join(FORMS)}
  （{'；'.join(f'{k} = {v}' for k, v in FORMS.items())}）
- lang：主要语言，en / es / 其他
- sells：是不是在带货或推销具体商品（提到下单、链接、店铺、折扣、品牌自己的号），true / false
- claims：向买家承诺了哪些卖点，只能从这里选 0–5 个，原样照抄：{'、'.join(CLAIMS)}
只输出 JSON：{{"items":[{{"i":0,"rel":true,"zh":"讲了什么","hook":"钩子","form":"实测证明","lang":"en","sells":true,"claims":["吸水快干"]}},{{"i":1,"rel":false,"zh":"下一条","hook":"","form":"其他","lang":"en","sells":false,"claims":[]}}]}}
每个 i 都要有，一条都不能省略。"""
    batches = [todo[k:k + 8] for k in range(0, len(todo), 8)]
    ask = lambda batch: ask_json(system, json.dumps([{"i": i, "desc": (v.get("desc") or v.get("caption") or "")[:500], "script": (v.get("script") or "")[:900]} for i, v in enumerate(batch)], ensure_ascii=False))
    for batch, res in zip(batches, pmap(ask, batches)):
        for it in res.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("i"), int) and 0 <= it["i"] < len(batch):
                cache[f"{key}:{batch[it['i']]['id']}"] = {"rel": bool(it.get("rel", True)), "zh": str(it.get("zh") or "")[:120], "hook": str(it.get("hook") or "")[:40],
                                                          "form": norm_form(it.get("form")), "lang": str(it.get("lang") or "")[:8], "sells": bool(it.get("sells")),
                                                          "claims": [c for c in (it.get("claims") or []) if c in CLAIMS][:5]}
        jdump(CACHE, cache)


def label_comments(rows, cache, key):
    """rows: [(vid, j, text)]。写 cache[f"{key}:{vid}:{j}"] = {zh, tag, topic}。"""
    rows = [(vid, ckey(t), t) for vid, _j, t in rows]
    todo = [r for r in rows if f"{key}:{r[0]}:{r[1]}" not in cache]
    desc = (CFG.get("content") or {}).get("desc") or {}
    system = f"""你在给 TikTok 视频评论区的评论归类。品类背景：{CFG.get('product', '')}
每条评论只能归到下面一类（原样照抄类名）：
{chr(10).join(f'- {t}：{desc.get(t, "")}' for t in CT)}
对每条输出 zh（一句中文意思）、tag（类名）。tag 是「买前疑问」或「质疑不信」时，再写 topic：问的 / 质疑的是哪件事，用 3–8 个字的中文短语，同一件事尽量用同一个说法（例如「多大尺寸」「能不能机洗」「真的吸水吗」「会不会发霉」「在哪买」「多少钱」）。
只输出 JSON：{{"items":[{{"i":0,"zh":"中文意思","tag":"买前疑问","topic":"能不能机洗"}},{{"i":1,"zh":"下一条","tag":"纯夸、互动"}}]}}
每个 i 都要有，一条都不能省略。"""
    batches = [todo[k:k + 40] for k in range(0, len(todo), 40)]
    ask = lambda batch: ask_json(system, json.dumps([{"i": i, "text": t[:240]} for i, (_, _, t) in enumerate(batch)], ensure_ascii=False))
    for batch, res in zip(batches, pmap(ask, batches)):
        for it in res.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("i"), int) and 0 <= it["i"] < len(batch) and norm_ct(it.get("tag")):
                vid, j, _t = batch[it["i"]]
                cache[f"{key}:{vid}:{j}"] = {"zh": str(it.get("zh") or "")[:100], "tag": norm_ct(it["tag"]), "topic": str(it.get("topic") or "")[:16]}
        jdump(CACHE, cache)


THINGS = [t for t in list(NEG) + list(POS) if t not in ("总体满意", "总体不满", "被视频种草", "回购、推荐")]
STANCE = {"质疑不信": "doubt", "买前疑问": "ask", "已买说好": "good", "已买说差": "bad"}


def label_things(rows, cache, key):
    """视频评论里在质疑、提问、已买反馈的那些，再标一次「说的是哪件事」——只能用商品评论那套词，这样两种声音能放在一张表里。
    rows: [(vid, text)]。写 cache[f"{key}:{vid}:{ckey(text)}"] = {"thing": 词或空}。"""
    rows = [(vid, ckey(t), t) for vid, t in rows]
    todo = [r for r in rows if f"{key}:{r[0]}:{r[1]}" not in cache]
    system = f"""下面是 TikTok 视频评论区里的评论。品类背景：{CFG.get('product', '')}
判断每条评论说的是下面哪一件事，只能选一个，原样照抄；哪件都不是就写空字符串。
质疑「真的防滑吗」选「防滑不跑」这类讲同一件事的词；问「会不会发霉」选「发霉发黑」；问尺寸选「尺寸合适」或「尺寸比想的小」里更贴的那个。
可选的词：{'、'.join(THINGS)}
只输出 JSON：{{"items":[{{"i":0,"thing":"防滑不跑"}},{{"i":1,"thing":""}}]}}
每个 i 都要有，一条都不能省略。"""
    batches = [todo[k:k + 40] for k in range(0, len(todo), 40)]
    ask = lambda batch: ask_json(system, json.dumps([{"i": i, "text": t[:240]} for i, (_, _, t) in enumerate(batch)], ensure_ascii=False))
    for batch, res in zip(batches, pmap(ask, batches)):
        for it in res.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("i"), int) and 0 <= it["i"] < len(batch):
                vid, ck, _t = batch[it["i"]]
                th = str(it.get("thing") or "").strip()
                cache[f"{key}:{vid}:{ck}"] = {"thing": th if th in THINGS else ""}
        jdump(CACHE, cache)


def video_voices(cache, hot_rows, content):
    """把视频评论（品类爆款的 + 对标品和竞品带货视频的）里说到具体事情的，按「哪件事 × 什么态度」收成一张表。"""
    out = []
    for r in hot_rows or []:
        for c in r.get("comments") or []:
            if c.get("tag") in STANCE and c.get("thing"):
                out.append({"thing": c["thing"], "stance": STANCE[c["tag"]], "text": c["text"], "zh": c.get("zh", ""), "likes": c.get("likes") or 0, "video": r["id"], "src": "品类爆款"})
    for p in ((content or {}).get("products") or {}).values():
        for c in p.get("comments") or []:
            th = (cache.get(f"ct:{c.get('video')}:{ckey(c.get('text') or '')}") or {}).get("thing")
            if c.get("tag") in STANCE and th:
                out.append({"thing": th, "stance": STANCE[c["tag"]], "text": c["text"], "zh": c.get("zh", ""), "likes": c.get("likes") or 0, "video": c.get("video"), "src": "对标品" if p.get("own") else "竞品"})
    return out


# ---------- 品类爆款 → hot.json ----------
def build_hot(cache, content):
    db = jload(RAW / "hot_videos.json") or {}
    vids = list((db.get("videos") or {}).values())
    if not vids:
        return None
    for v in vids:                                         # 评论区每条视频只看点赞最高的 60 条（再多归类成本太高，靠后的多是表情和 @）
        v["commentsAll"] = len(v.get("comments") or [])
        v["comments"] = sorted(v.get("comments") or [], key=lambda c: -(c.get("likes") or 0))[:60]
    if not NO_LLM:
        label_videos(vids, cache, "h")
        label_comments([(v["id"], j, c["text"]) for v in vids for j, c in enumerate(v.get("comments") or [])], cache, "hc")
        label_things([(v["id"], c["text"]) for v in vids for c in (v.get("comments") or [])
                      if (cache.get(f"hc:{v['id']}:{ckey(c['text'])}") or {}).get("tag") in STANCE], cache, "ht")
    rows = []
    for v in vids:
        lab = cache.get(f"h:{v['id']}") or {}
        if lab and not lab.get("rel"):
            continue
        cs = []
        for j, c in enumerate(v.get("comments") or []):
            cl = cache.get(f"hc:{v['id']}:{ckey(c['text'])}") or {}
            cs.append({**c, "zh": cl.get("zh", ""), "tag": cl.get("tag", ""), "topic": cl.get("topic", ""),
                       "thing": (cache.get(f"ht:{v['id']}:{ckey(c['text'])}") or {}).get("thing", "")})
        rows.append({k: v.get(k) for k in ("id", "desc", "plays", "likes", "commentCount", "shares", "saves", "dur", "creator", "followers", "isAd", "url", "created", "hashtags", "commentsAll")}
                    | {"zh": lab.get("zh", ""), "hook": lab.get("hook", ""), "form": lab.get("form", ""), "lang": lab.get("lang") or v.get("lang") or "", "sells": bool(lab.get("sells") or v.get("anchor")),
                       "claims": lab.get("claims", []), "hasScript": bool(v.get("capUrl") or v.get("script")), "comments": cs,      # 平台给了自动字幕 = 有人说话（字幕只下载了播放最高的那批，不能拿「下没下载」当口播）
                       "published": dt.date.fromtimestamp(v["created"]).isoformat() if v.get("created") else ""})
    rows.sort(key=lambda r: -r["plays"])
    n = len(rows)
    if not n:
        return None
    cut = max(1, n // 5)
    hot, rest = rows[:cut], rows[cut:]

    def profile(rs):
        m = len(rs) or 1
        forms = collections.Counter(r["form"] or "未归类" for r in rs)
        return {"n": len(rs), "medianPlays": median([r["plays"] for r in rs]), "medianDur": median([r["dur"] for r in rs]),
                "sells": round(sum(1 for r in rs if r["sells"]) / m * 100), "speech": round(sum(1 for r in rs if r["hasScript"]) / m * 100),
                "es": round(sum(1 for r in rs if r["lang"] == "es") / m * 100), "forms": [[f, c, round(c / m * 100)] for f, c in forms.most_common()],
                "medianFollowers": median([r["followers"] for r in rs]),
                "likeRate": round(sum(r["likes"] for r in rs) / max(1, sum(r["plays"] for r in rs)) * 100, 1)}

    by_form = []
    for f in list(FORMS) + ["未归类"]:
        rs = [r for r in rows if (r["form"] or "未归类") == f]
        if rs:
            by_form.append({"form": f, "desc": FORMS.get(f, ""), "n": len(rs), "inHot": sum(1 for r in hot if (r["form"] or "未归类") == f), "medianPlays": median([r["plays"] for r in rs]),
                            "sells": round(sum(1 for r in rs if r["sells"]) / len(rs) * 100), "best": {k: rs[0][k] for k in ("id", "zh", "hook", "plays", "url", "creator")}})
    by_form.sort(key=lambda x: -(x["medianPlays"] or 0))
    claims = collections.Counter(c for r in rows for c in r["claims"])
    hot_claims = collections.Counter(c for r in hot for c in r["claims"])
    # 评论区
    cm = [dict(c, video=r["id"], plays=r["plays"]) for r in rows for c in r["comments"]]
    tags = collections.Counter(c["tag"] for c in cm if c["tag"])
    topics = collections.defaultdict(lambda: {"n": 0, "likes": 0, "ex": [], "kind": ""})
    for c in cm:
        if c["tag"] in ("买前疑问", "质疑不信") and c["topic"]:
            t = topics[c["topic"]]
            t["n"] += 1
            t["likes"] += c["likes"]
            t["kind"] = c["tag"]
            if len(t["ex"]) < 3:
                t["ex"].append([c["text"], c["zh"]])
    qs = sorted(([k, v] for k, v in topics.items()), key=lambda kv: (-kv[1]["n"], -kv[1]["likes"]))
    # 一条一条看：每条有评论区的视频，它自己的评论分布、问得最多的、点赞最高的
    by_video = []
    for r in rows:
        if not r["comments"]:
            continue
        tg = collections.Counter(c["tag"] for c in r["comments"] if c["tag"])
        tp = collections.Counter(c["topic"] for c in r["comments"] if c["tag"] in ("买前疑问", "质疑不信") and c["topic"])
        said = [c for c in r["comments"] if c["tag"] and c["tag"] != "无关"]
        by_video.append({k2: r.get(k2) for k2 in ("id", "zh", "hook", "form", "plays", "likes", "commentCount", "dur", "creator", "url", "sells", "claims", "published")}
                        | {"pulled": r.get("commentsAll") or len(r["comments"]), "labeled": len(r["comments"]), "tags": dict(tg), "topics": tp.most_common(4),
                           "top": [{k2: c.get(k2) for k2 in ("text", "zh", "tag", "thing", "likes")} for c in sorted(said, key=lambda c: (c["tag"] in ("纯夸、互动",), -c["likes"]))[:8]]})
    by_video.sort(key=lambda x: (-sum(n for t, n in x["tags"].items() if t in STANCE), -sum(n for t, n in x["tags"].items() if t != "无关"), -(x["commentCount"] or 0)))   # 质疑、提问、已买反馈多的排前面
    # 火的是不是卖的：对标品和竞品的带货视频有成交数据
    sell = []
    for pid in (content or {}).get("order", []):
        p = content["products"][pid]
        for v in p["videos"]:
            fl = cache.get(f"vf:{v['id']}") or {}
            sell.append({"id": v["id"], "product": p["name"], "own": p["own"], "zh": v.get("zh", ""), "hook": v.get("hook", ""), "form": fl.get("form", ""), "plays": v["plays"], "gmv": v["gmv"],
                         "units": v["units"], "isAd": v["isAd"], "dur": v["dur"], "url": v["url"], "gpm": round(v["gmv"] / v["plays"] * 1000, 1) if v["plays"] else None,
                         "claims": v.get("claims", [])})
    by_plays = sorted(sell, key=lambda r: -r["plays"])
    by_gmv = sorted(sell, key=lambda r: -r["gmv"])
    k = max(1, len(sell) // 5)
    top_p, top_g = {r["id"] for r in by_plays[:k]}, {r["id"] for r in by_gmv[:k]}
    form_sell = []
    for f in FORMS:
        rs = [r for r in sell if r["form"] == f]
        if rs:
            form_sell.append({"form": f, "n": len(rs), "plays": sum(r["plays"] for r in rs), "gmv": round(sum(r["gmv"] for r in rs)),
                              "gpm": round(sum(r["gmv"] for r in rs) / max(1, sum(r["plays"] for r in rs)) * 1000, 1)})
    form_sell.sort(key=lambda x: -x["gpm"])
    hot_json = {
        "asOf": dt.date.today().isoformat(), "keywords": (CFG.get("content") or {}).get("hot_keywords") or [], "window": "近半年",
        "source": "TikHub 关键词搜视频（按最多赞 + 综合排序）、视频评论区、自动字幕；成交数据来自 FastMoss 的带货视频榜",
        "note": "按关键词搜出来的，不是平台全量榜单；和品类无关的视频已由模型判断后去掉。形式、钩子、卖点是模型读文案和字幕写的，画面本身没看。",
        "total": n, "removed": len(vids) - n, "hotCut": cut, "labeled": any(r["zh"] for r in rows),
        "hot": profile(hot), "rest": profile(rest), "byForm": by_form,
        "claims": [[c, k2, hot_claims.get(c, 0)] for c, k2 in claims.most_common()],
        "videos": [{k2: v for k2, v in r.items() if k2 != "comments"} | {"commentsPulled": len(r["comments"])} for r in rows[:40]],
        "comments": {"n": len(cm), "pulled": sum(v.get("commentsAll") or 0 for v in vids), "videos": sum(1 for r in rows if r["comments"]), "tags": dict(tags), "tagPolarity": CT,
                     "top": sorted(cm, key=lambda c: -c["likes"])[:40], "questions": [{"q": q, **v} for q, v in qs[:15]]},
        "byVideo": by_video,
        "sell": {"n": len(sell), "overlap": len(top_p & top_g), "k": k, "byForm": form_sell,
                 "topGmv": by_gmv[:8], "topPlays": by_plays[:8],
                 "adGpm": round(sum(r["gmv"] for r in sell if r["isAd"]) / max(1, sum(r["plays"] for r in sell if r["isAd"])) * 1000, 1),
                 "organicGpm": round(sum(r["gmv"] for r in sell if not r["isAd"]) / max(1, sum(r["plays"] for r in sell if not r["isAd"])) * 1000, 1)},
    }
    jdump(DATA / "hot.json", hot_json)
    return hot_json, rows


# ---------- Agent 起草：开头钩子和镜头脚本 ----------
def draft_cards(cards, by_tag, cache):
    """内容行动卡上的「钩子」和「镜头脚本」由模型按这张卡自己的依据起草；数字和禁用说法过校验，过不了的句子直接丢。"""
    def ban_words(c):
        return [w for d in (c.get("brief") or {}).get("dont", []) for w in re.findall(r"「([^」]{1,12})」", d)]

    todo = []
    for c in cards:
        if c.get("kind") != "内容":
            continue
        row = by_tag.get(c["tag"]) or {}
        facts = {"选题": c["title"], "行动": c["action"], "依据": c.get("why", []), "商品卡评论原话": [v[0] for v in (c.get("voice") or [])[:3]],
                 "视频评论原话": [e[0] for e in ((row.get("vc") or {}).get("ex") or [])[:3]], "要讲": c["brief"].get("say", []), "必须拍到": c["brief"].get("show", []),
                 "不要": c["brief"].get("dont", []), "参考视频": [{"讲了什么": r.get("zh"), "开头": r.get("hook"), "形式": r.get("form")} for r in (c.get("refs") or [])[:2]],
                 "要回答的问题": c.get("question") or [q["q"] for q in (c.get("questions") or [])[:3]]}
        key = "d:" + ckey(json.dumps(facts, ensure_ascii=False, sort_keys=True))
        c["_dk"], c["_facts"] = key, facts
        if key not in cache and not NO_LLM:
            todo.append(c)
    system = f"""你是带货短视频的编导，给 TikTok 卖家起草一条 15–30 秒视频的开头和镜头脚本。品类背景：{CFG.get('product', '')}
只根据给你的事实写：不要编任何数字，不要用「不要」里点名的说法，不要承诺事实里没有的效果。开头尽量借买家原话里的场景和用词，但写成中文。
输出 JSON：{{"hooks":["开头第一句，不超过 18 个字","第二个备选","第三个备选"],"beats":[{{"shot":"拍什么","line":"说什么，可以留空"}}],"caption":"发布时配的一句文案，不超过 40 个字"}}
beats 写 4–6 个镜头，按先后顺序。只输出 JSON。"""
    res = pmap(lambda c: ask_json(system, json.dumps(c["_facts"], ensure_ascii=False)), todo) if todo else []
    for c, r in zip(todo, res):
        if isinstance(r, dict) and r.get("hooks"):
            cache[c["_dk"]] = r
    if todo:
        jdump(CACHE, cache)
    for c in cards:
        r = cache.get(c.pop("_dk", None) or "")
        facts = c.pop("_facts", None)
        if not r or not facts:
            continue
        ftext, bans = json.dumps(facts, ensure_ascii=False), ban_words(c)

        def ok(t):
            t = str(t or "")
            return all(n in ftext for n in re.findall(r"\d+(?:\.\d+)?", t)) and not any(b in t for b in bans)
        hooks = [str(h).strip()[:30] for h in (r.get("hooks") or []) if isinstance(h, str) and h.strip() and ok(h)][:3]
        beats = [{"shot": str(b.get("shot") or "").strip()[:110], "line": str(b.get("line") or "").strip()[:110]} for b in (r.get("beats") or [])
                 if isinstance(b, dict) and (b.get("shot") or b.get("line")) and ok(b.get("shot")) and ok(b.get("line"))][:6]
        if hooks:
            c["draft"] = {"by": "Agent", "hooks": hooks, "beats": beats, "caption": str(r.get("caption") or "").strip()[:60] if ok(r.get("caption")) else "",
                          "note": "模型按这张卡的依据起草；带了事实里没有的数字、或用了「不要」里的说法的句子已经丢掉"}
            txt = "开头备选：" + " / ".join(hooks) + ("\n镜头：" + "；".join(f"{i + 1}. {b['shot']}" + (f"（{b['line']}）" if b["line"] else "") for i, b in enumerate(beats)) if beats else "")
            for d in c.get("do") or []:                      # 原来的做法文字不动（经典版页面和课件截图按它写的）；带起草的另存一份给新版界面用
                if d["way"] != "自己拍":
                    d["withDraft"] = d["text"] + "\n" + txt


# ---------- 声音 → 行动 ----------
def quotes(U, tag, k=3, low=None, maxw=28):
    out = []
    for r in sorted(U, key=lambda r: (len((r.get("en") or "").split()) > maxw, -(r.get("likes") or 0))):
        if tag in r.get("tags", []) and r.get("en") and (low is None or (r["star"] <= 3) == low) and len(r["en"].split()) >= 4:
            out.append([r["en"][:220], r.get("zh", ""), f"{r['star']}★"])
            if len(out) >= k:
                break
    return out


def build_loop(cache, content, hot_rows, hot_json):
    d = jload(DATA / OWN / "data.json")
    if not d:
        return None
    voccfg.canonicalize(d, CFG)
    U = [r for r in d.get("reviews", []) if not r.get("vine")]
    N = len(U)
    cnt = collections.Counter(t for r in U for t in r.get("tags", []))
    calc = d.get("calc") or {}
    cmp_rows = {r["name"]: r for r in (calc.get("compare") or {}).get("rows", [])}
    pri = {r["name"]: r for r in calc.get("priority") or []}
    ownc = ((content or {}).get("products") or {}).get(OWN) or {}
    own_v = ownc.get("videos") or []
    labeled = sum(1 for v in own_v if v.get("zh")) or len(own_v) or 1
    claim_v = collections.Counter(c for v in own_v for c in v.get("claims", []))
    nature, acts, book = LP.get("nature") or {}, [k for k in (LP.get("actions") or {}) if not k.startswith("_")], LP.get("playbook") or {}
    # 所有可参考的视频：爆款 + 对标品和竞品的带货视频
    pool = [dict(r, src="品类爆款", gmv=None) for r in (hot_rows or [])]
    for pid in (content or {}).get("order", []):
        p = content["products"][pid]
        for v in p["videos"]:
            fl = cache.get(f"vf:{v['id']}") or {}
            pool.append({"id": v["id"], "zh": v.get("zh", ""), "hook": v.get("hook", ""), "form": fl.get("form", ""), "plays": v["plays"], "gmv": v["gmv"], "url": v["url"], "creator": v.get("creator", ""),
                         "claims": v.get("claims", []), "src": "对标品" if p["own"] else f"竞品 {p['brand'] or p['name']}", "sells": True})

    def refs(claims, k=4):
        rs = [v for v in pool if set(v.get("claims") or []) & set(claims)]
        rs.sort(key=lambda v: (-(v.get("gmv") or 0), -(v.get("plays") or 0)))
        seen, out = set(), []
        for v in sorted(rs, key=lambda v: -(v.get("plays") or 0))[:2] + rs:      # 两条最火的 + 卖得最好的
            if v["id"] not in seen:
                seen.add(v["id"])
                out.append({k2: v.get(k2) for k2 in ("id", "zh", "hook", "form", "plays", "gmv", "url", "creator", "src")})
        return out[:k]

    rows, cards = [], []
    STATE = loopstate.load(DATA)
    # 第二种声音：视频评论。按「说的是哪件事」对到同一套词上；一行声音的「一家子」= 这个词 + 和它对着的词（防滑不跑 ↔ 会滑、吸盘吸不住）
    VV = video_voices(cache, hot_rows, content)

    def vc_of(tag):
        fam = {tag} | set(REV.get(tag, [])) | set(OPP.get(tag, []))
        hit = sorted([x for x in VV if x["thing"] in fam], key=lambda x: -x["likes"])
        if not hit:
            return None
        st = collections.Counter(x["stance"] for x in hit)
        return {"n": len(hit), "doubt": st.get("doubt", 0), "ask": st.get("ask", 0), "good": st.get("good", 0), "bad": st.get("bad", 0),
                "videos": len({x["video"] for x in hit}), "ex": [[x["text"][:200], x["zh"], x["src"], x["stance"], x["video"]] for x in hit[:4]]}

    def vc_why(v):
        if not v:
            return ""
        bits = [f"{n} 条{l}" for n, l in ((v["doubt"], "质疑"), (v["ask"], "提问"), (v["bad"], "已买说差"), (v["good"], "已买说好")) if n]
        return f"视频评论区里 {v['n']} 条在说这件事（{'、'.join(bits)}，来自 {v['videos']} 条视频）"
    demo = jload(DATA / "loop_demo.json") or {}
    demo_by_tag = {c["tag"]: c for c in demo.get("cards") or [] if not c["tag"].startswith("_")}      # 已经在跑的（演示）卡：这些声音不再另起草一张
    ctx = {}

    def make_card(tag, action, why, kind_claims, slow_metric=None, start=None, target=None, voice=None):
        pb = book.get(tag) or {}
        rf = refs(pb.get("refs") or kind_claims)          # 口径里可以指定「参考视频看哪个卖点」，没写就用和这个问题对着的卖点
        if tag == "_回答":                                  # 用视频回答：参考「回复评论」这种形式里最火的和卖得最好的
            rs = sorted([v for v in pool if v.get("form") == "回复评论"], key=lambda v: (-(v.get("gmv") or 0), -(v.get("plays") or 0)))
            rf = [{k2: v.get(k2) for k2 in ("id", "zh", "hook", "form", "plays", "gmv", "url", "creator", "src")} for v in rs[:4]]
        ref = rf[0] if rf else None
        brief = {"say": pb.get("say", []), "show": pb.get("show", []), "dont": pb.get("dont", []), "card": pb.get("card", ""), "product": pb.get("product", "")}
        lines = [f"选题：{pb.get('title', tag)}"] + ([f"要讲：{'；'.join(brief['say'])}"] if brief["say"] else []) + ([f"必须拍到：{'；'.join(brief['show'])}"] if brief["show"] else []) + ([f"不要：{'；'.join(brief['dont'])}"] if brief["dont"] else [])
        do = [{"way": "自己拍", "text": "照「必须拍到」逐条拍，一条视频只讲这一件事，15–30 秒。"},
              {"way": "交给达人", "text": "\n".join(lines + ([f"参考视频：{ref['url']}"] if ref else []))},
              {"way": "接视频复刻", "text": "\n".join([f"参考视频：{ref['url']}" if ref else "参考视频：（先在「内容」页挑一条）", f"我的商品：{CFG['own'].get('name', '')}",
                                                     f"保留它的结构{('（' + ref['form'] + '）') if ref and ref.get('form') else ''}和开头钩子的做法，内容换成我的商品。"] + lines[1:]), "url": FRAMELAB}]
        kind = "内容" if ("内容" in action or action.startswith("用视频") or action.startswith("站得住")) else ("产品" if "产品" in action else "服务")
        return {"tag": tag, "action": action, "kind": kind, "title": pb.get("title", tag), "status": "待决定", "demo": False, "why": why, "voice": voice or [],
                "brief": brief, "refs": rf, "do": do,
                "verify": {"fast": ["这条视频每千次播放带来多少成交", "评论区里还有多少人在问 / 质疑这件事"],
                           "slow": {"metric": slow_metric or f"评论里提「{tag}」的占比", "start": start, "target": target, "window": "发布后 4 周"}}}

    def add_card(*a, **k):
        card = make_card(*a, **k)
        card["id"] = loopstate.card_id(STATE, a[0])          # 一个声音一张卡，编号给了就不变
        cards.append(card)
        return card["id"]

    # 问题
    for tag in d.get("tagsNeg", []):
        c = cnt.get(tag, 0)
        if tag == "总体不满" or c < TH.get("row_min_neg", 5):
            continue
        share = round(c / N * 100, 1)
        cr, pr = cmp_rows.get(tag, {}), pri.get(tag, {})
        avg, weak = cr.get("avg"), cr.get("verdict") == "短板"
        nat = nature.get(tag, "产品")
        rel_claims = REV.get(tag, [])
        told = sum(claim_v.get(x, 0) for x in rel_claims)
        if nat == "服务":
            action = "客服履约"
        elif nat == "期望":
            action = "做内容说清楚"
        elif weak and told:
            action = "内容降调 + 改产品"
        elif weak:
            action = "改产品"
        elif avg is not None and avg >= TH.get("comp_worse_min", 3) and avg >= share * TH.get("comp_worse_ratio", 1.5):
            action = "做内容对打"
        else:
            action = "先观察"
        why = [f"{c} 人提到，占 {share}%" + (f"，其中 {pr['lowStar']}% 给了 1–3 星" if pr.get("lowStar") is not None else ""),
               (f"竞品平均 {avg}%" + ("，我们明显更高" if weak else "")) if avg is not None else "竞品没有可比数据",
               (f"对标品 {told} 条视频在讲相反的卖点（{'、'.join(x for x in rel_claims if claim_v.get(x))}）" if told else "对标品的视频没讲这件事") if rel_claims else ""]
        vc = vc_of(tag)
        why = [w for w in why + [vc_why(vc)] if w]
        tgt = f"{avg}% 以下（竞品平均）" if avg is not None and avg < share else f"{round(share / 2, 1)}% 以下"
        card = None
        if tag in demo_by_tag:
            card = demo_by_tag[tag]["id"]
            ctx[tag] = dict(action=action, why=why, claims=rel_claims, start=f"{share}%", target=tgt, voice=quotes(U, tag, 3))
        elif action in ("做内容说清楚", "内容降调 + 改产品", "改产品", "做内容对打") and tag in book and len(cards) < 5:
            card = add_card(tag, action, why, rel_claims or [], start=f"{share}%", target=tgt, voice=quotes(U, tag, 3))
        rows.append({"tag": tag, "pol": "neg", "stage": NEG.get(tag, ""), "count": c, "share": share, "lowStar": pr.get("lowStar"), "compAvg": avg, "weak": weak,
                     "told": told, "toldOf": labeled, "nature": nat, "action": action, "card": card, "vc": vc})
    # 好评
    for tag in d.get("tagsPos", []):
        c = cnt.get(tag, 0)
        if tag in ("总体满意", "被视频种草") or c < TH.get("row_min_pos", 10):
            continue
        share = round(c / N * 100, 1)
        told = claim_v.get(tag, 0)
        bad = sum(cnt.get(x, 0) for x in OPP.get(tag, []))
        cr = cmp_rows.get(tag, {})
        if bad >= c:
            action = "有争议，先别主推"                       # 说反话的人不比夸的人少：放大它只会招来更多「和说的不一样」
        elif tag in CLAIMS and told / labeled < TH.get("claim_low_share", 0.34):
            action = "做内容放大"
        elif bad > c * 0.3 and told:
            action = "讲了，但有人不认"
        else:
            action = "站得住，继续讲"
        vc = vc_of(tag)
        why = [f"{c} 人在夸，占 {share}%", f"对标品 {told} / {labeled} 条视频在讲" if tag in CLAIMS else "买家自己的事，视频讲不了", f"说反话的 {bad} 人" if bad else "", vc_why(vc)]
        why = [w for w in why if w]
        card = None
        if tag in demo_by_tag:
            card = demo_by_tag[tag]["id"]
            ctx[tag] = dict(action=action, why=why, claims=[tag], start=f"{share}%", target="不低于现在", voice=quotes(U, tag, 3), slow_metric=f"评论里夸「{tag}」的占比")
        elif action == "做内容放大" and tag in book and len(cards) < 6:
            card = add_card(tag, action, why, [tag], slow_metric=f"评论里夸「{tag}」的占比", start=f"{share}%", target="不低于现在", voice=quotes(U, tag, 3))
        rows.append({"tag": tag, "pol": "pos", "stage": POS.get(tag, ""), "count": c, "share": share, "lowStar": None, "compAvg": cr.get("avg"), "weak": False,
                     "told": told, "toldOf": labeled, "nature": "卖点", "action": action, "card": card, "vc": vc})
    # 只在视频评论里出现的声音：商品卡评论里没人提（或不到上表门槛），但评论区有人在问、在质疑
    seen_tags = {r["tag"] for r in rows}
    covered = set()
    for r in rows:
        covered |= {r["tag"]} | set(REV.get(r["tag"], [])) | set(OPP.get(r["tag"], []))
    only = collections.Counter(x["thing"] for x in VV if x["thing"] not in covered)
    for tag, n in only.most_common():
        if n < 2 or tag in seen_tags:
            continue
        vc = vc_of(tag)
        rows.append({"tag": tag, "pol": "neg" if tag in NEG else "pos", "stage": {**NEG, **POS}.get(tag, ""), "count": cnt.get(tag, 0), "share": round(cnt.get(tag, 0) / N * 100, 1),
                     "lowStar": None, "compAvg": cmp_rows.get(tag, {}).get("avg"), "weak": False, "told": sum(claim_v.get(x, 0) for x in ([tag] if tag in POS else REV.get(tag, []))), "toldOf": labeled,
                     "nature": "买前顾虑" if (vc["doubt"] + vc["ask"]) else "评论区有人提", "action": "用视频回答" if (vc["doubt"] + vc["ask"]) else "先观察", "card": None, "vc": vc, "onlyVideo": True})
        covered |= {tag} | set(REV.get(tag, [])) | set(OPP.get(tag, []))
    # 评论区常问的 → 用视频回答
    qs = ((hot_json or {}).get("comments") or {}).get("questions") or []
    if qs:
        top = qs[:5]
        why = ["品类爆款的评论区里，问得最多的是：" + "、".join(f"{q['q']}（{q['n']} 次）" for q in top)]
        add_card("_回答", "用视频回答", why, [], slow_metric="评论区里重复提问的占比", start="—", target="同一个问题不再被反复问",
                 voice=[[e[0], e[1], q["q"]] for q in top for e in q["ex"][:1]])
        cards[-1]["questions"] = top
    # 评论变选题：评论区里在问、在质疑的，按「被问了几次 × 点赞」排，挑出值得拍成回复视频的
    cand = collections.defaultdict(lambda: {"n": 0, "likes": 0, "ex": None, "kind": "", "thing": ""})
    for r in hot_rows or []:
        for c in r.get("comments") or []:
            if c.get("tag") in ("买前疑问", "质疑不信") and (c.get("topic") or c.get("thing")):
                t = cand[c.get("topic") or c["thing"]]
                t["n"] += 1
                t["likes"] += c.get("likes") or 0
                t["kind"], t["thing"] = c["tag"], c.get("thing") or t["thing"]
                if not t["ex"] or (c.get("likes") or 0) > t["ex"]["likes"]:
                    t["ex"] = {"text": c["text"], "zh": c.get("zh", ""), "likes": c.get("likes") or 0, "video": r["id"]}
    made = {x.get("topic") for x in STATE.get("custom") or []}
    topics = [{"topic": k, **v, "made": k in made} for k, v in sorted(cand.items(), key=lambda kv: -(kv[1]["n"] * 100 + min(kv[1]["likes"], 300)))[:10]]   # 先看被问了几次，再看点赞（点赞封顶，免得一条高赞闲聊排第一）
    # 人从评论区的问题直接起的卡（页面上点「起成一张卡」）
    for cu in STATE.get("custom") or []:
        rf_first = next(({k2: v.get(k2) for k2 in ("id", "zh", "hook", "form", "plays", "gmv", "url", "creator", "src")} for v in pool if v["id"] == cu.get("video")), None)
        card = make_card("_回答", "用视频回答", [f"评论区在问：{cu['topic']}" + (f"（{cu['n']} 次）" if cu.get("n") else "")], [], slow_metric="评论区里再问这件事的条数",
                         start="—", target="不再被反复问", voice=[[cu.get("text", ""), cu.get("zh", ""), "视频评论"]])
        card.update({"id": cu["id"], "title": f"回复评论：{cu['topic']}", "question": cu["topic"], "fromComment": True})
        if rf_first:
            card["refs"] = [rf_first] + [x for x in card["refs"] if x["id"] != rf_first["id"]][:3]
        cards.append(card)
    loopstate.save(DATA, STATE)
    # 演示卡：进度和两圈的数字是造的；选题、要拍什么、参考视频照真实数据和口径补
    demo_cards = []
    for dc in demo.get("cards") or []:
        if dc["tag"] in ctx and vc_why(vc_of(dc["tag"])) not in ctx[dc["tag"]]["why"]:
            ctx[dc["tag"]]["why"] = [w for w in ctx[dc["tag"]]["why"] + [vc_why(vc_of(dc["tag"]))] if w]
        cx = ctx.get(dc["tag"]) or dict(action=dc.get("action", "用视频回答"), why=["（演示）" + (dc.get("timeline") or [["", ""]])[0][1]], claims=[], start=None, target=None, voice=[])
        base = make_card(dc["tag"], cx["action"], cx["why"], cx["claims"], slow_metric=cx.get("slow_metric"), start=cx.get("start"), target=cx.get("target"), voice=cx.get("voice"))
        base.update({k: v for k, v in dc.items() if k not in ("action",) or dc["tag"] not in ctx})
        demo_cards.append(base)
    order = {a: i for i, a in enumerate(acts)}
    rows.sort(key=lambda r: (order.get(r["action"], 99), -r["count"]))
    by_tag = {r["tag"]: r for r in rows}
    draft_cards(demo_cards + cards, by_tag, cache)
    out = {"asOf": dt.date.today().isoformat(), "own": {"pid": OWN, "name": CFG["own"].get("name", "")},
           "note": "「用什么接」由脚本按口径里的规则判（问题的性质、和竞品比、视频讲没讲）；内容怎么拍是口径里的起步建议，不是结论。",
           "actions": {k: v for k, v in (LP.get("actions") or {}).items() if not k.startswith("_")}, "framelab": FRAMELAB,
           "rows": rows, "cards": demo_cards + cards, "demoNote": demo.get("note", ""),
           "voices": {"reviews": N, "videoComments": len(VV), "videoCommentsFrom": len({x["video"] for x in VV})},
           "topics": topics,
           "counts": dict(collections.Counter(r["action"] for r in rows))}
    jdump(DATA / "loop.json", out)
    return out


def main():
    cache = jload(CACHE, {})
    content = jload(DATA / "content.json")
    # 带货视频补「形式」（content.py 只标了讲什么和卖点）
    if content and not NO_LLM:
        pv = [{"id": v["id"], "desc": v.get("caption", ""), "script": v.get("script", "")} for p in content["products"].values() for v in p["videos"]]
        label_videos(pv, cache, "vf")
    if content and not NO_LLM:
        label_things([(c.get("video"), c.get("text") or "") for p in content["products"].values() for c in (p.get("comments") or []) if c.get("tag") in STANCE], cache, "ct")
    res = build_hot(cache, content)
    hot_json, hot_rows = res if res else (None, [])
    lp = build_loop(cache, content, hot_rows, hot_json)
    print("hot.json：" + (f"{hot_json['total']} 条相关视频（去掉无关 {hot_json['removed']}），评论 {hot_json['comments']['n']} 条，问题 {len(hot_json['comments']['questions'])} 类" if hot_json else "没有爆款数据（先跑 tk_hot.py）")
          + "；loop.json：" + (f"{len(lp['rows'])} 行声音，{len(lp['cards'])} 张行动卡 {lp['counts']}" if lp else "没有对标品数据"))


if __name__ == "__main__":
    main()
