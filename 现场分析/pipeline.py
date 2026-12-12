"""一条品线从「打完标」到「页面能看」的全部计算，一条命令跑完。数字全部由脚本算。

用法：python3 现场分析/pipeline.py <品线目录>            例：python3 现场分析/pipeline.py 品线/浴室地垫
步骤（任何一步失败都接着跑后面的，结尾一起报）：
  1. 补清单   每个产品的 data.json：按口径补 tagsNeg / tagsPos / tagStage / problems（带「该谁改」和改法）/ praises（带怎么用）
  2. 算分析   analyze.py：自家（对标品）带上全部竞品算对比，竞品各算各的
  3. 写结论   每个产品的 summary / insight：照算出来的数填模板句，不让模型写数字
  4. 平台对比 xplat.json：同一套标签下，TikTok 商品卡评论和亚马逊评论各有多少人在说（这条品线两个平台都有数据时才出）
  5. 看板     dashboard.py（自家）
  6. 报告     render.py（每个产品一页式报告）
  7. 内容侧   content.py（有 _content/ 原始数据时）：带货视频、口播脚本、视频评论 → content.json，并把内容评论并进自家「内容触达」这一段
  8. 闭环     loop.py（口径里有 loop 段时）：声音 → 用哪种行动接、行动卡 → loop.json；品类爆款内容 → hot.json
"""
import collections
import json
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

if len(sys.argv) < 2:
    sys.exit(__doc__)
LINE = (ROOT / sys.argv[1]).resolve() if not pathlib.Path(sys.argv[1]).is_absolute() else pathlib.Path(sys.argv[1])
CFG_PATH, DATA = LINE / "voc.config.json", LINE / "数据"
os.environ["VOC_CONFIG"], os.environ["VOC_DATA_DIR"] = str(CFG_PATH), str(DATA)
import voccfg  # noqa: E402

CFG = voccfg.load(HERE)
OWN = CFG["own"]["asin"].upper()
PLAT = {"amazon": "亚马逊", "tiktok": "TikTok"}
REPORT = []


def jload(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def jdump(p, d):
    pathlib.Path(p).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def ids():
    return sorted(p.parent.name for p in DATA.glob("*/data.json") if p.parent.name.isalnum())


def plat(d):
    return (d.get("product") or {}).get("platform") or "amazon"


def run(cmd):
    r = subprocess.run([sys.executable, *map(str, cmd)], capture_output=True, text=True, env=os.environ)
    return r.returncode, (r.stdout + r.stderr).strip()


def step(name, fn):
    try:
        msg = fn()
        REPORT.append((name, True, msg or ""))
        print(f"✓ {name}：{msg or '完成'}")
    except Exception as e:  # 一步坏了不拦后面
        REPORT.append((name, False, str(e)))
        print(f"✗ {name}：{e}")


# ---- 1. 补清单 ----
def s_fill():
    neg = {t: s for t, s in CFG["tags"]["neg"].items() if not t.startswith("_")}
    pos = {t: s for t, s in CFG["tags"]["pos"].items() if not t.startswith("_")}
    by_tag = (CFG.get("owners") or {}).get("by_tag") or {}
    fixes, uses = (CFG["tags"].get("fix") or {}), (CFG["tags"].get("use") or {})
    n = 0
    if not by_tag:
        return "这条品线的口径没有 owners.by_tag（是照搬来的老数据），清单保持原样"
    for a in ids():
        p = DATA / a / "data.json"
        d = jload(p)
        voccfg.canonicalize(d, CFG)
        U = [r for r in d.get("reviews", []) if not r.get("vine")]
        cnt = collections.Counter(t for r in U for t in r.get("tags", []))
        d["tagsNeg"] = sorted([t for t in neg if cnt[t]], key=lambda t: -cnt[t])
        d["tagsPos"] = sorted([t for t in pos if cnt[t]], key=lambda t: -cnt[t])
        d["tagStage"] = {t: {**neg, **pos}[t] for t in d["tagsNeg"] + d["tagsPos"]}
        old_p = {x.get("tag", x.get("name")): x for x in d.get("problems", [])}
        old_g = {x.get("tag", x.get("name")): x for x in d.get("praises", [])}
        d["problems"] = [{**old_p.get(t, {}), "name": t, "stage": neg[t], "owner": old_p.get(t, {}).get("owner") or by_tag.get(t, ""),
                          "fix": fixes.get(t) or old_p.get(t, {}).get("fix", ""), "count": cnt[t]} for t in d["tagsNeg"]]
        d["praises"] = [{**old_g.get(t, {}), "name": t, "use": uses.get(t) or old_g.get(t, {}).get("use", ""), "count": cnt[t]} for t in d["tagsPos"]]
        for r in d.get("reviews", []):
            r.setdefault("src", "tk_shop" if plat(d) == "tiktok" else "amazon")
        jdump(p, d)
        n += 1
    return f"{n} 个产品"


# ---- 2. 算分析 ----
def s_analyze():
    comps = [a for a in CFG.get("competitors", []) if (DATA / a / "data.json").exists()]
    fails = []
    for a in ids():
        cmd = [HERE / "analyze.py", DATA / a / "data.json"]
        if a == OWN:
            cmd += ["--vs", *[DATA / c / "data.json" for c in comps]]
        rc, out = run(cmd)
        if rc:
            fails.append(f"{a}: {out[-160:]}")
    if fails:
        raise RuntimeError("；".join(fails))
    return f"{len(ids())} 个产品，自家带 {len(comps)} 个竞品对比"


# ---- 3. 写结论（模板句，数字全取自 calc） ----
def s_summary():
    for a in ids():
        p = DATA / a / "data.json"
        d = jload(p)
        if not ((CFG.get("owners") or {}).get("by_tag")):
            continue                                        # 照搬来的老数据：结论是 Agent 写的，不覆盖
        calc = d.get("calc") or {}
        U = [r for r in d.get("reviews", []) if not r.get("vine")]
        N = len(U)
        if not N:
            continue
        low = round(sum(1 for r in U if r["star"] <= 3) / N * 100)
        pri = (calc.get("priority") or [])[:3]
        cnt = collections.Counter(t for r in U for t in r.get("tags", []))
        pos = [t for t in d.get("tagsPos", []) if t != "总体满意" and cnt[t]][:2]
        src = "TikTok 商品卡" if plat(d) == "tiktok" else "亚马逊"
        s = f"读了 {N} 条{' ' if src[0].isascii() else ''}{src}评论，{low}% 是 1–3 星。"
        if pri:
            s += "最伤评分的是" + "、".join(f"「{x['name']}」（{x['ofReviews']}% 的人提到）" for x in pri) + "。"
        if pos:
            s += "买家最认的是" + "、".join(f"「{t}」（{cnt[t]} 人）" for t in pos) + "。"
        d["summary"] = s
        pu = d.get("pulled") or {}
        ins = []
        if pu.get("platformTotal"):
            ins.append(f"平台上共 {pu['platformTotal']} 条评论，这里是按时间倒序最近的 {N + (pu.get('noText') or 0)} 条" + (f"，其中 {pu['noText']} 条只打星没写字、不参与分析" if pu.get("noText") else ""))
        cs = d.get("contentStage")
        if cs:
            ins.append(f"内容评论 {cs['n']} 条已并进「内容触达」这一段")
        d["insight"] = "；".join(ins) + ("。" if ins else "")
        jdump(p, d)
    return "完成"


# ---- 4. 平台对比 ----
def s_xplat():
    pools = collections.defaultdict(list)
    names = collections.defaultdict(list)
    for a in ids():
        d = jload(DATA / a / "data.json")
        voccfg.canonicalize(d, CFG)
        U = [r for r in d.get("reviews", []) if not r.get("vine")]
        pools[plat(d)] += U
        names[plat(d)].append((d.get("product") or {}).get("name") or a)
    if len(pools) < 2:
        (DATA / "xplat.json").unlink(missing_ok=True)
        return "只有一个平台的数据，不出"
    neg = [t for t in CFG["tags"]["neg"] if not t.startswith("_")]
    pos = [t for t in CFG["tags"]["pos"] if not t.startswith("_")]
    stage_of = {**CFG["tags"]["neg"], **CFG["tags"]["pos"]}
    rows = []
    for t in neg + pos:
        row = {"name": t, "kind": "neg" if t in neg else "pos", "stage": stage_of[t]}
        for pf, U in pools.items():
            c = sum(1 for r in U if t in r.get("tags", []))
            row[pf] = {"count": c, "share": round(c / len(U) * 100, 1) if U else None}
        if any(row[pf]["count"] for pf in pools):
            a, b = row.get("tiktok", {}).get("share") or 0, row.get("amazon", {}).get("share") or 0
            row["gap"] = round(a - b, 1)
            rows.append(row)
    meta = {pf: {"name": PLAT.get(pf, pf), "n": len(U), "products": names[pf], "lowStar": round(sum(1 for r in U if r["star"] <= 3) / len(U) * 100, 1),
                 "medianWords": sorted(len((r.get("en") or "").split()) for r in U)[len(U) // 2]} for pf, U in pools.items()}
    tk_more = sorted([r for r in rows if r["kind"] == "neg" and r["gap"] >= 2], key=lambda r: -r["gap"])[:5]
    amz_more = sorted([r for r in rows if r["kind"] == "neg" and r["gap"] <= -2], key=lambda r: r["gap"])[:5]
    jdump(DATA / "xplat.json", {"platforms": meta, "rows": rows, "tkMore": [r["name"] for r in tk_more], "amzMore": [r["name"] for r in amz_more],
                                "note": "占比 = 提到这个标签的评论 ÷ 该平台全部有字评论；同一套标签、同一个模型打标。两边是同品类不同商品，看的是平台买家的差别，不是同一款产品的差别。"})
    return "、".join(f"{meta[pf]['name']} {meta[pf]['n']} 条" for pf in meta)


# ---- 5. 看板 / 6. 报告 ----
def s_dashboard():
    comps = [a for a in CFG.get("competitors", []) if (DATA / a / "data.json").exists()]
    rc, out = run([HERE / "dashboard.py", DATA / OWN / "data.json", "--vs", *[DATA / c / "data.json" for c in comps]])
    if rc:
        raise RuntimeError(out[-300:])
    return out.splitlines()[-1][:120] if out else "完成"


def s_render():
    fails = []
    for a in ids():
        rc, out = run([HERE / "render.py", DATA / a / "data.json"])
        if rc:
            fails.append(f"{a}: {out[-120:]}")
    if fails:
        raise RuntimeError("；".join(fails))
    return f"{len(ids())} 份"


# ---- 7. 内容侧 ----
def s_content():
    if not (DATA / "_content").exists():
        return "没有 _content/ 原始数据，跳过"
    rc, out = run([HERE / "content.py", LINE] + (["--no-llm"] if "--no-llm" in sys.argv else []))
    if rc:
        raise RuntimeError(out[-300:])
    return out.splitlines()[-1][:160] if out else "完成"


# ---- 8. 闭环（TikTok 品线）：声音 → 用哪种行动接、行动卡、品类爆款内容 ----
def s_loop():
    if not CFG.get("loop"):
        return "这条品线的口径没有 loop 段，跳过"
    rc, out = run([HERE / "loop.py", LINE] + (["--no-llm"] if "--no-llm" in sys.argv else []))
    if rc:
        raise RuntimeError(out[-300:])
    return out.splitlines()[-1][:200] if out else "完成"


def main():
    only = set(a for a in sys.argv[2:] if not a.startswith("--"))
    steps = [("补清单", s_fill), ("内容侧", s_content), ("算分析", s_analyze), ("写结论", s_summary), ("平台对比", s_xplat), ("闭环", s_loop), ("看板", s_dashboard), ("报告", s_render)]
    for name, fn in steps:
        if only and name not in only:
            continue
        step(name, fn)
    bad = [n for n, ok, _ in REPORT if not ok]
    print("完成" + (f"，有失败：{'、'.join(bad)}" if bad else "，全部通过"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
