"""VOC 算数脚本：所有数字都从评论标签里算，AI 不手算。

用法：
  python3 analyze.py <ASIN>/data.json                       # 分析一个产品
  python3 analyze.py <ASIN>/data.json --vs <竞品>/data.json ...  # 加上竞品对比

做六件事，结果写回 data.json 的 calc 字段（并同步 problems / praises 的条数和 journey）：
  1. 体检：读入、送测、分析条数；没有标签的评论；没定阶段的标签；AI 写的条数和实际不符的。
  2. 帕累托（二八）：问题按人数排，算累计占比，标出占了八成抱怨的那几件。
  3. 下钻：按款式算评论数、平均星级、差评占比；找出集中在某个款式的问题。
  4. 用户旅程：每个标签按 tagStage 归到阶段，算每段的满意度。
  5. 竞品对比（有 --vs 时）：同一套标签下，我和每个竞品、竞品平均各占多少。
  6. Alexa 对照（data.json 有 alexa 块时）：评论里的问题 Alexa 提没提，它多说了什么。不计入任何条数。
  7. 优先级分：每个问题 = 提到它的评论占比 × 这些评论里 1–3 星的占比（= 全部评论里「提到它且给了低星」的比例）。
     二八管「谁最多人说」，优先级分管「谁最伤评分」，两者一起看。
  8. 按月看：最近 12 个月每个问题的占比和当月评论数，用同一套标签重跑，看问题在变多还是变少。
  9. 机会分：每个问题 = 4–5 星评论里提到它的条数 ÷ 全部评论数（买家觉得「还行，但是」）。优先级分管先止血，机会分管先下手。
 10. 凑合榜：买家自己动手补救了什么（reviews[].diy，tag.py 打）——多少人、占比、代价、其中还有多少仍给 4–5 星、挂在哪个问题上。
 11. 人群 / 场景：谁在买、用在哪（reviews[].who / where）——每个人群的条数、平均星级、差评占比，以及集中在某个人群的问题（算法同款式下钻）。
     10、11 只在评论补过这三个字段后才有（tag.py --extra）；没补过就不写这两块。

口径：
  - 只算非送测（vine=false）评论；一条评论提到同一个标签只算一次。
  - 差评 = 1–3 星。
  - 旅程满意度 = (这一段说好的人数 − 说不好的人数) ÷ 提到这一段的人数 × 100，范围 −100 到 +100。
  - 款式集中度 = 这个问题在该款式的占比 ÷ 该款式在全部评论里的占比。算「集中」的四个阈值在 voc.config.json 的 thresholds.sku_hot。
  - problems / praises 的名称和标签不一样时，用 "tag" 字段指明对应哪个标签。
  - 标签名、旅程环节、阈值都来自项目根目录的 voc.config.json（唯一真相源）。data.json 里用了别名会被自动换成一级标签并在体检里提醒。
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voccfg  # noqa: E402

CFG = None          # main() 里按 data.json 的位置加载
K = 1.0             # 脱敏投影倍数（data.json projection.k）：机会榜 / 凑合榜 / 人群集中的条数门槛按真实样本量（条数 ÷ K）判断
NO_SKU = "款式未标"


def TH(*keys):
    v = CFG["thresholds"]
    for k in keys:
        v = v[k]
    return v


def load(path):
    p = pathlib.Path(path).resolve()
    return p, json.loads(p.read_text(encoding="utf-8"))


def base(d):
    U = [r for r in d["reviews"] if not r.get("vine")]
    return U, len(U)


def count(U, tag):
    return sum(1 for r in U if tag in r.get("tags", []))


def avg_star(rows):
    return round(sum(r["star"] for r in rows) / len(rows), 2) if rows else None


def pct(a, b):
    return round(a / b * 100, 1) if b else 0.0


def check(d, U, N):
    neg, pos = d.get("tagsNeg", []), d.get("tagsPos", [])
    known = set(neg) | set(pos)
    used = {t for r in U for t in r.get("tags", [])}
    stage_of = d.get("tagStage", {})
    fixed = []
    for group in ("problems", "praises"):
        for item in d.get(group, []):
            tag = item.get("tag", item["name"])
            if tag not in known:
                fixed.append(f'{item["name"]}：对不上标签，没改（在这一项里加 "tag": "标签名"）')
                continue
            real = count(U, tag)
            if item.get("count") != real:
                fixed.append(f'{item["name"]}：{item.get("count")} → {real}')
                item["count"] = real
            if group == "problems":
                hidden = sum(1 for r in U if tag in r.get("tags", []) and r["star"] >= 4)
                if hidden:
                    item["hidden"] = hidden
                else:
                    item.pop("hidden", None)
    vneg, vpos, _ = voccfg.vocab(CFG)
    owners, oalias = set(CFG["owners"]["list"]), {k: v for k, v in CFG["owners"]["alias"].items() if not k.startswith("_")}
    bad_owner = []
    for item in d.get("problems", []):
        for part in str(item.get("owner") or "").split("·"):
            part = part.strip()
            if part and oalias.get(part, part) not in owners:
                bad_owner.append(f'{item["name"]}：{part}')
    return {
        "read": len(d["reviews"]),
        "vine": len(d["reviews"]) - N,
        "analyzed": N,
        "untagged": sum(1 for r in U if not r.get("tags")),
        "unknownTags": sorted(used - known),
        "notInVocab": sorted(used - vneg - vpos),
        "noStage": sorted(t for t in used & known if t not in stage_of),
        "badOwner": bad_owner,
        "countFixed": fixed,
        "taggedPct": pct(sum(1 for r in U if r.get("tags")), N),
    }


def pareto(d, U, N):
    rows = [{"name": t, "count": count(U, t)} for t in d.get("tagsNeg", [])]
    rows = sorted([r for r in rows if r["count"]], key=lambda r: -r["count"])
    total = sum(r["count"] for r in rows)
    cum, core_done = 0, False
    for r in rows:
        cum += r["count"]
        hit = [x for x in U if r["name"] in x.get("tags", [])]
        low = pct(sum(1 for x in hit if x["star"] <= 3), len(hit))
        r.update(
            ofReviews=pct(r["count"], N),
            ofComplaints=pct(r["count"], total),
            cum=pct(cum, total),
            avgStar=avg_star(hit),
            lowStar=low,
            priority=round(pct(r["count"], N) * low / 100, 1),
            hiCount=sum(1 for x in hit if x["star"] >= 4),
            opportunity=pct(sum(1 for x in hit if x["star"] >= 4), N),
            core=not core_done,
        )
        if r["cum"] >= TH("pareto_core_pct"):
            core_done = True
    core = [r for r in rows if r["core"]]
    return {
        "mentions": total,
        "rows": rows,
        "coreCount": len(core),
        "coreShare": core[-1]["cum"] if core else 0,
        "avgStarAll": avg_star(U),
    }


def priority(par):
    rows = sorted(par["rows"], key=lambda r: (-r["priority"], -r["count"]))
    return [{"rank": i + 1, "name": r["name"], "count": r["count"], "ofReviews": r["ofReviews"], "lowStar": r["lowStar"],
             "avgStar": r["avgStar"], "priority": r["priority"]} for i, r in enumerate(rows)]


def opportunity(par):
    """好评里的「但是」：4–5 星里提到这个问题的条数 ÷ 全部评论数。条数不到 thresholds.opportunity.min_count 的不上榜。"""
    low = (CFG["thresholds"].get("opportunity") or {}).get("min_count", 3)
    rows = sorted([r for r in par["rows"] if r["hiCount"] / K >= low and r["name"] != "总体不满"], key=lambda r: (-r["opportunity"], -r["count"]))
    return [{"rank": i + 1, "name": r["name"], "count": r["count"], "hiCount": r["hiCount"], "hiShare": pct(r["hiCount"], r["count"]),
             "opportunity": r["opportunity"], "priority": r["priority"]} for i, r in enumerate(rows)]


def extra_done(U):
    """补过三个附加字段的评论（tag.py 写了 xtagger）。"""
    return [r for r in U if r.get("xtagger")]


def diy(d, U):
    """凑合榜。分母 = 补过字段的评论数。词表最后一项是兜底（其他做法），说不出具体做什么，不建议起草行动。"""
    X = extra_done(U)
    if not X:
        return None
    n = len(X)
    th = CFG["thresholds"].get("diy") or {}
    neg = [t for t in d.get("tagsNeg", []) if t != "总体不满"]
    rows = []
    for name in voccfg.extras(CFG)["diy"]:
        hit = [r for r in X if name in (r.get("diy") or [])]
        if not hit:
            continue
        top = sorted(((t, count(hit, t)) for t in neg), key=lambda x: -x[1])
        share = pct(len(hit), n)
        rows.append({"name": name, "count": len(hit), "share": share, "cost": voccfg.diy_cost(CFG, name), "avgStar": avg_star(hit),
                     "hiShare": pct(sum(1 for r in hit if r["star"] >= 4), len(hit)),
                     "top": [{"name": t, "count": c} for t, c in top if c][:2],
                     "act": name != voccfg.extras(CFG)["diy"][-1] and len(hit) / K >= th.get("min_count", 3) and share >= th.get("min_pct", 1)})
    rows.sort(key=lambda r: -r["count"])
    anyone = [r for r in X if r.get("diy")]
    return {"n": n, "people": len(anyone), "share": pct(len(anyone), n), "hiShare": pct(sum(1 for r in anyone if r["star"] >= 4), len(anyone)), "rows": rows}


def segments(d, U, field):
    """人群（who）或场景（where）：每个分组的条数、平均星级、差评占比、前两个问题；以及集中在某个分组的问题。
    分母 = 补过字段的评论；集中度 = 问题在该分组的占比 ÷ 在全部（补过字段的）评论里的占比。"""
    X = extra_done(U)
    if not X:
        return None
    n = len(X)
    neg = [t for t in d.get("tagsNeg", []) if t != "总体不满"]
    h = CFG["thresholds"].get("segment_hot") or CFG["thresholds"]["sku_hot"]
    groups = {g: [r for r in X if g in (r.get(field) or [])] for g in voccfg.extras(CFG)[field]}
    rows, hot = [], []
    for g, rs in groups.items():
        if not rs:
            continue
        top = sorted(((t, count(rs, t)) for t in neg), key=lambda x: -x[1])
        rows.append({"name": g, "n": len(rs), "share": pct(len(rs), n), "avgStar": avg_star(rs), "negShare": pct(sum(1 for r in rs if r["star"] <= 3), len(rs)),
                     "top": [{"name": t, "count": c, "share": pct(c, len(rs))} for t, c in top if c][:2], "small": len(rs) / K < h["min_seg_reviews"]})
        for t in neg:
            total, c = count(X, t), count(rs, t)
            if total < 2 or not c:
                continue
            lift = (c / len(rs)) / (total / n)
            if c / K >= h["min_count"] and len(rs) / K >= h["min_seg_reviews"] and lift >= h["lift"] and pct(c, len(rs)) >= pct(total, n) + h["margin_pct"]:
                hot.append({"name": t, "seg": g, "count": c, "total": total, "segShare": pct(c, len(rs)), "allShare": pct(total, n), "lift": round(lift, 1)})
    rows.sort(key=lambda r: -r["n"])
    said = [r for r in X if r.get(field)]
    return {"n": n, "said": len(said), "saidShare": pct(len(said), n), "avgStarAll": avg_star(X), "negShareAll": pct(sum(1 for r in X if r["star"] <= 3), n),
            "rows": rows, "hot": sorted(hot, key=lambda x: -x["lift"])}


def monthly(d, U, months=12):
    import datetime as dt
    if not U:
        return None
    last = max(dt.date.fromtimestamp(r["t"] / 1000) for r in U)
    keys = []
    y, m = last.year, last.month
    for _ in range(months):
        keys.append(f"{y}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    keys.reverse()
    bucket = {k: [] for k in keys}
    for r in U:
        k = dt.date.fromtimestamp(r["t"] / 1000).strftime("%Y-%m")
        if k in bucket:
            bucket[k].append(r)
    n = [len(bucket[k]) for k in keys]
    rows = []
    for t in d.get("tagsNeg", []):
        total = count(U, t)
        if total < 2:
            continue
        hit = [sum(1 for r in bucket[k] if t in r.get("tags", [])) for k in keys]
        rows.append({"name": t, "total": total, "hit": hit, "share": [pct(h, c) if c else None for h, c in zip(hit, n)]})
    rows.sort(key=lambda r: -r["total"])
    return {"months": keys, "n": n, "rows": rows, "sparse": sum(1 for c in n if c < 5)}


def drill(d, U, N):
    groups = {}
    for r in U:
        groups.setdefault(r.get("sku") or NO_SKU, []).append(r)
    neg = d.get("tagsNeg", [])
    skus = []
    for sku, rows in sorted(groups.items(), key=lambda kv: (kv[0] == NO_SKU, -len(kv[1]))):
        top = sorted(((t, count(rows, t)) for t in neg), key=lambda x: -x[1])
        top = [t for t in top if t[1]][:2]
        skus.append({
            "sku": sku,
            "n": len(rows),
            "share": pct(len(rows), N),
            "avgStar": avg_star(rows),
            "negShare": pct(sum(1 for r in rows if r["star"] <= 3), len(rows)),
            "top": [{"name": t, "count": c, "share": pct(c, len(rows))} for t, c in top],
            "small": len(rows) < TH("sku_hot", "min_sku_reviews"),
        })
    hot = []
    for t in neg:
        total = count(U, t)
        if total < 2:
            continue
        for sku, rows in groups.items():
            if sku == NO_SKU:
                continue
            c = count(rows, t)
            lift = (c / total) / (len(rows) / N) if c else 0
            h = TH("sku_hot")
            if c >= h["min_count"] and len(rows) >= h["min_sku_reviews"] and lift >= h["lift"] and pct(c, len(rows)) >= pct(total, N) + h["margin_pct"]:
                hot.append({
                    "name": t, "sku": sku, "count": c, "total": total,
                    "skuShare": pct(c, len(rows)), "allShare": pct(total, N), "lift": round(lift, 1),
                })
    return {"skus": skus, "hot": sorted(hot, key=lambda h: -h["lift"]), "unlabeled": len(groups.get(NO_SKU, []))}


def journey(d, U):
    stage_of = d.get("tagStage", {})
    order = list(CFG["stages"]["order"])
    order = order + [s for s in dict.fromkeys(stage_of.values()) if s not in order]
    neg, pos = set(d.get("tagsNeg", [])), set(d.get("tagsPos", []))
    out = []
    # 「内容触达」这一段：除了评论里讲到视频的，还把内容评论（带货视频评论区，content.py 写进 contentStage）算进来
    cs_name, cs = CFG["stages"].get("content_stage"), d.get("contentStage") or {}
    for st in order:
        tags = [t for t, s in stage_of.items() if s == st]
        extra = cs if (st == cs_name and cs.get("talked")) else None
        if not tags and not extra:
            continue
        p = sorted([[t, count(U, t)] for t in tags if t in pos and count(U, t)], key=lambda x: -x[1])
        n = sorted([[t, count(U, t)] for t in tags if t in neg and count(U, t)], key=lambda x: -x[1])
        good = sum(1 for r in U if any(t in pos for t in r.get("tags", []) if stage_of.get(t) == st))
        bad = sum(1 for r in U if any(t in neg for t in r.get("tags", []) if stage_of.get(t) == st))
        talked = sum(1 for r in U if any(stage_of.get(t) == st for t in r.get("tags", [])))
        row = {"n": st}
        if extra:
            row["reviews"] = {"good": good, "bad": bad, "talked": talked}
            row["content"] = {"good": extra.get("good", 0), "bad": extra.get("bad", 0), "talked": extra["talked"], "videos": extra.get("videos")}
            p = sorted(p + [[f"内容评论：{t}", c] for t, c in extra.get("pos", [])], key=lambda x: -x[1])
            n = sorted(n + [[f"内容评论：{t}", c] for t, c in extra.get("neg", [])], key=lambda x: -x[1])
            good, bad, talked = good + extra.get("good", 0), bad + extra.get("bad", 0), talked + extra["talked"]
        if not talked:
            continue
        row.update({"pos": p, "neg": n, "good": good, "bad": bad, "talked": talked, "score": round((good - bad) / talked * 100)})
        out.append(row)
    return out


def compare(d, U, N, others):
    mine_tags = [(t, "neg") for t in d.get("tagsNeg", [])] + [(t, "pos") for t in d.get("tagsPos", [])]
    comps = []
    for path in others:
        _, c = load(path)
        voccfg.canonicalize(c, CFG)
        cu, cn = base(c)
        comps.append({"asin": c["product"]["asin"], "name": c["product"].get("name") or c["product"].get("title") or c["product"]["asin"], "brand": c["product"].get("brand", ""),
                      "platform": c["product"].get("platform") or "amazon",
                      "n": cn, "avgStar": avg_star(cu), "negShare": pct(sum(1 for r in cu if r["star"] <= 3), cn),
                      "_U": cu, "_tags": set(c.get("tagsNeg", [])) | set(c.get("tagsPos", []))})
    rows = []
    for t, kind in mine_tags:
        mc = count(U, t)
        vals = [pct(count(c["_U"], t), c["n"]) if t in c["_tags"] else None for c in comps]
        have = [v for v in vals if v is not None]
        if not mc and not any(have):
            continue
        avg = round(sum(have) / len(have), 1) if have else None
        mine = pct(mc, N)
        verdict = ""
        if avg is not None:
            cth = TH("compare")
            big = mc >= cth["weak_min_count"] and mine >= max(avg * cth["weak_ratio"], avg + cth["weak_margin_pct"])
            small = avg >= cth["better_min_avg_pct"] and mine <= avg * cth["better_ratio"]
            if kind == "neg" and big:
                verdict = "短板"
            elif kind == "neg" and small:
                verdict = "比竞品好"
            elif kind == "pos" and big:
                verdict = "卖点"
            elif kind == "pos" and small:
                verdict = "不如竞品"
        rows.append({"name": t, "kind": kind, "mine": mine, "mineCount": mc, "comps": vals, "avg": avg, "verdict": verdict})
    only = sorted({t for c in comps for t in c["_tags"]} - {t for t, _ in mine_tags})
    for c in comps:
        c.pop("_U"), c.pop("_tags")
    return {"mine": {"n": N, "avgStar": avg_star(U), "negShare": pct(sum(1 for r in U if r["star"] <= 3), N)},
            "comps": comps, "rows": rows, "compOnlyTags": only}


def alexa(d, U, N):
    """Alexa 问答：它是平台对评论的 AI 归纳，不计入任何条数，只和评论结论对照。"""
    A = d.get("alexa") or {}
    items = A.get("items", [])
    if not items:
        return None
    neg = d.get("tagsNeg", [])
    said = {}
    for i in items:
        for t in i.get("tags", []):
            said[t] = said.get(t, 0) + 1
    ranked = sorted(neg, key=lambda t: -count(U, t))
    rows = [{"tag": t, "reviews": count(U, t), "ofReviews": pct(count(U, t), N), "alexa": said.get(t, 0)}
            for t in ranked if count(U, t)]
    stance = {}
    for i in items:
        if i.get("stance"):
            stance[i["stance"]] = stance.get(i["stance"], 0) + 1
    top = [r for r in rows[:3]]
    return {
        "n": len(items),
        "filled": sum(1 for i in items if i.get("zh")),
        "stance": stance,
        "rows": rows,
        "topCovered": sum(1 for r in top if r["alexa"]),
        "topN": len(top),
        "missed": [r["tag"] for r in rows if r["reviews"] >= 2 and not r["alexa"]],
        "alexaOnly": sorted(t for t in said if t not in set(neg) | set(d.get("tagsPos", []))),
    }


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    others = args[args.index("--vs") + 1:] if "--vs" in args else []
    path, d = load(args[0])
    global CFG, K
    CFG = voccfg.load(path)
    K = float((d.get("projection") or {}).get("k") or 1) or 1.0
    notes = voccfg.canonicalize(d, CFG)
    U, N = base(d)
    if not N:
        sys.exit("没有可分析的评论（全部是送测或为空）")
    errs = voccfg.validate(d)
    if errs:
        sys.exit("data.json 结构不对（字段说明见 现场分析/data.schema.json）：\n  " + "\n  ".join(errs))
    calc = {"check": check(d, U, N), "pareto": pareto(d, U, N), "drill": drill(d, U, N)}
    calc["priority"] = priority(calc["pareto"])
    calc["monthly"] = monthly(d, U)
    calc["opportunity"] = opportunity(calc["pareto"])
    dy = diy(d, U)
    if dy:
        calc["diy"] = dy
        calc["segments"] = {"who": segments(d, U, "who"), "where": segments(d, U, "where")}
    if d.get("tagStage"):
        d["journey"] = journey(d, U)
    if others:
        calc["compare"] = compare(d, U, N, others)
    ax = alexa(d, U, N)
    if ax:
        calc["alexa"] = ax
    d["calc"] = calc
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    c, p, dr = calc["check"], calc["pareto"], calc["drill"]
    print(f"体检：读入 {c['read']}，送测 {c['vine']}，分析 {c['analyzed']}，没打标签 {c['untagged']}（打标覆盖 {c['taggedPct']}%，验收线 {CFG['acceptance']['tag_coverage_pct']}%）")
    if notes["aliased"]:
        print("  ℹ 别名已换成一级标签：" + "、".join(f"{a}→{b}" for a, b in notes["aliased"].items()))
    for k, label in (("unknownTags", "标签不在 tagsNeg/tagsPos 里"), ("notInVocab", "标签不在 voc.config.json 词表里（先加进去再用）"),
                     ("noStage", "标签没定阶段"), ("badOwner", "该谁改 不在 owners 列表里"), ("countFixed", "条数已按标签改正")):
        if c[k]:
            print(f"  ⚠ {label}：{'、'.join(c[k])}")
    print(f"二八：{p['coreCount']} 个问题占了 {p['coreShare']}% 的抱怨 → " + " / ".join(r["name"] for r in p["rows"] if r["core"]))
    top = calc["priority"][:3]
    print("优先级分（提到占比 × 低星占比）：" + "  ".join(f"{r['name']} {r['priority']}（{r['ofReviews']}% × {r['lowStar']}%）" for r in top))
    if calc["opportunity"]:
        print("机会分（好评里的「但是」）：" + "  ".join(f"{r['name']} {r['opportunity']}（{r['hiCount']}/{r['count']} 条在 4–5 星）" for r in calc["opportunity"][:3]))
    if dy:
        print(f"凑合：{dy['people']} 人自己动手补救（{dy['share']}%，其中 {dy['hiShare']}% 仍给 4–5 星）" + ("：" + "  ".join(f"{r['name']} {r['count']} 人" for r in dy["rows"][:3]) if dy["rows"] else ""))
        for f, zh in (("who", "人群"), ("where", "场景")):
            sg = calc["segments"][f]
            print(f"{zh}：{sg['said']} 条提到（{sg['saidShare']}%）" + ("：" + "  ".join(f"{r['name']} {r['n']} 条 {r['avgStar']}★" for r in sg["rows"][:4]) if sg["rows"] else ""))
            for x in sg["hot"]:
                print(f"  {zh}集中：「{x['name']}」在「{x['seg']}」占 {x['segShare']}%（全部 {x['allShare']}%，{x['lift']} 倍）")
    mo = calc["monthly"]
    if mo and mo["rows"]:
        r0 = mo["rows"][0]
        print(f"按月看：{mo['months'][0]}~{mo['months'][-1]}，「{r0['name']}」各月占比 " + " ".join("—" if v is None else f"{v:g}%" for v in r0["share"][-6:]) + f"（月评论数 {mo['n'][-6:]}）")
    for h in dr["hot"]:
        print(f"款式集中：「{h['name']}」在 {h['sku']} 占 {h['skuShare']}%（全部 {h['allShare']}%，{h['lift']} 倍）")
    if d.get("tagStage"):
        print("旅程满意度：" + "  ".join(f"{s['n']} {s['score']:+d}（{s['talked']} 人）" for s in d["journey"]))
    if others:
        bad = [r for r in calc["compare"]["rows"] if r["verdict"]]
        print("竞品对比：" + ("；".join(f"{r['name']} {r['verdict']}（我 {r['mine']}% / 竞品平均 {r['avg']}%）" for r in bad) or "没有明显差距"))
    if ax:
        print(f"Alexa：{ax['n']} 条回答（已读懂 {ax['filled']}）；评论前 {ax['topN']} 个问题它提到了 {ax['topCovered']} 个"
              + (f"；评论里有、它没提：{'、'.join(ax['missed'])}" if ax["missed"] else ""))
        if ax["filled"] < ax["n"]:
            print("  ⚠ 还有 Alexa 回答没写中文意思和标签")
    print(path)


if __name__ == "__main__":
    main()
