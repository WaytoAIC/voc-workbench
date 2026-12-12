"""品类爆款内容（TikTok）：按关键词搜视频、拉评论区、取口播字幕，存成 <数据目录>/_content/hot_videos.json，hot.py 再算成 hot.json。

用法：VOC_CONFIG=<口径> VOC_DATA_DIR=<数据目录> python3 现场分析/_tools/tk_hot.py [--pages 3] [--comment-videos 25] [--comment-pages 3] [--no-subs] [--dry-run]
- 搜索：TikHub tiktok/app/v3/fetch_video_search_result，关键词取口径 content.hot_keywords；每个词按「最多赞」翻 --pages 页（一页 20 条）+ 综合排序 1 页，近半年
- 评论：TikHub tiktok/app/v3/fetch_video_comments，只拉评论数最多的 --comment-videos 条视频，每条最多 --comment-pages 页（一页 50 条）
- 字幕：搜索结果里带自动字幕链接（WebVTT）的视频，直接下载转成文字（有口播的才有；免费）
- 每次调用约 $0.001，记进工作台的取数台账；超过 TIKHUB_BUDGET_USD（默认 1）就停
- 不留评论人昵称；原始返回不存（太大），只存归一后的字段
"""
import json
import os
import pathlib
import re
import sys
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import fmcli  # noqa: E402
import voccfg  # noqa: E402

ARGS = sys.argv[1:]
if not os.environ.get("VOC_DATA_DIR"):
    sys.exit("先设 VOC_DATA_DIR（品线的数据目录）")
DATA = pathlib.Path(os.environ["VOC_DATA_DIR"]).expanduser()
OUT = DATA / "_content"
OUT.mkdir(parents=True, exist_ok=True)
CFG = voccfg.load()
KEYWORDS = (CFG.get("content") or {}).get("hot_keywords") or []
BUDGET = float(os.environ.get("TIKHUB_BUDGET_USD", "1"))


def opt(name, default):
    return int(ARGS[ARGS.index(name) + 1]) if name in ARGS else default


PAGES, N_CVID, C_PAGES, DRY, NO_SUBS = opt("--pages", 3), opt("--comment-videos", 25), opt("--comment-pages", 3), "--dry-run" in ARGS, "--no-subs" in ARGS

home = pathlib.Path.home() / "dev/tikhub-eval"
if not (home / "tikhub.py").exists():
    sys.exit("本机没有 TikHub 客户端（~/dev/tikhub-eval/tikhub.py）")
sys.path.insert(0, str(home))
import tikhub  # noqa: E402


def spent():
    if not fmcli.LEDGER.exists():
        return 0.0
    return sum((json.loads(l).get("usd") or 0) for l in fmcli.LEDGER.read_text(encoding="utf-8").splitlines() if '"tikhub"' in l)


def call(path, note, **params):
    if spent() + 0.001 > BUDGET:
        raise RuntimeError(f"TikHub 已花 ${spent():.3f}，到预算 ${BUDGET} 了：先问人")
    res = tikhub.call(path, **params)
    ok = bool(res.get("ok"))
    fmcli.log({"source": "tikhub", "tool": path.split("/")[-1], "args": {k: v for k, v in params.items()}, "usd": 0.001 if ok else 0, "ok": ok, "note": note})
    time.sleep(0.25)
    return res.get("data") if ok else None


def find_videos(o, out):
    if isinstance(o, dict):
        if "aweme_id" in o and isinstance(o.get("statistics"), dict):
            out.append(o)
            return
        for v in o.values():
            find_videos(v, out)
    elif isinstance(o, list):
        for v in o:
            find_videos(v, out)


def norm(v, kw):
    s, a, vd = v["statistics"], v.get("author") or {}, v.get("video") or {}
    caps = ((vd.get("cla_info") or {}).get("caption_infos")) or []
    cap = next((c for c in caps if str(c.get("lang", "")).startswith("eng")), caps[0] if caps else None)
    sells = bool(v.get("anchors") or v.get("products_info") or v.get("bottom_products") or (v.get("commerce_info") or {}).get("branded_content_type"))
    return {"id": str(v["aweme_id"]), "desc": (v.get("desc") or "").strip()[:800], "lang": v.get("desc_language") or "", "created": v.get("create_time"),
            "plays": s.get("play_count") or 0, "likes": s.get("digg_count") or 0, "commentCount": s.get("comment_count") or 0, "shares": s.get("share_count") or 0,
            "saves": s.get("collect_count") or 0, "dur": round((vd.get("duration") or 0) / 1000) or None,
            "creator": a.get("unique_id") or "", "followers": a.get("follower_count"), "isAd": bool(v.get("is_ads")), "anchor": sells,
            "hashtags": [t.get("hashtag_name") for t in (v.get("text_extra") or []) if t.get("hashtag_name")][:12],
            "url": f"https://www.tiktok.com/@{a.get('unique_id', '')}/video/{v['aweme_id']}", "capUrl": (cap or {}).get("url"), "capLang": (cap or {}).get("lang"), "kw": [kw]}


def vtt_text(raw):
    lines, out = raw.splitlines(), []
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("WEBVTT") or "-->" in ln or ln.isdigit():
            continue
        ln = re.sub(r"<[^>]+>", "", ln)
        if not out or out[-1] != ln:
            out.append(ln)
    return " ".join(out)[:2500]


def main():
    if not KEYWORDS:
        sys.exit("口径里没有 content.hot_keywords")
    store = OUT / "hot_videos.json"
    db = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {"videos": {}, "searched": []}
    vids = db["videos"]
    plan = [(kw, 1, off) for kw in KEYWORDS for off in range(0, PAGES * 20, 20)] + [(kw, 0, 0) for kw in KEYWORDS]
    todo = [p for p in plan if list(p) not in db["searched"]]
    print(f"关键词 {len(KEYWORDS)} 个；要搜 {len(todo)} 次（已搜 {len(plan) - len(todo)} 次）；TikHub 已花 ${spent():.3f} / 预算 ${BUDGET}")
    if DRY:
        return
    for kw, sort, off in todo:
        data = call("tiktok/app/v3/fetch_video_search_result", f"爆款搜索 {kw} 排序{sort} 偏移{off}", keyword=kw, offset=off, count=20, sort_type=sort, publish_time=180, region="US")
        if data is None:
            continue
        found = []
        find_videos(data, found)
        for v in found:
            n = norm(v, kw)
            if n["id"] in vids:
                old = vids[n["id"]]
                old["kw"] = sorted(set(old.get("kw", []) + [kw]))
                for k in ("plays", "likes", "commentCount", "shares", "saves"):
                    old[k] = max(old.get(k) or 0, n[k])
                if n.get("capUrl"):
                    old["capUrl"], old["capLang"] = n["capUrl"], n["capLang"]
            else:
                vids[n["id"]] = n
        db["searched"].append([kw, sort, off])
        store.write_text(json.dumps(db, ensure_ascii=False), encoding="utf-8")
    print(f"视频 {len(vids)} 条（去重后）")
    # 字幕：有口播的才有
    if not NO_SUBS:
        got = 0
        for v in sorted(vids.values(), key=lambda v: -v["plays"])[:80]:
            if v.get("script") is not None or not v.get("capUrl"):
                continue
            try:
                with urllib.request.urlopen(urllib.request.Request(v["capUrl"], headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
                    v["script"] = vtt_text(r.read().decode("utf-8", "replace"))
                got += 1
            except Exception:
                v["script"] = ""
        store.write_text(json.dumps(db, ensure_ascii=False), encoding="utf-8")
        print(f"字幕新取 {got} 条；有字幕的共 {sum(1 for v in vids.values() if v.get('script'))} 条")
    # 评论区：评论最多的那批
    hot = sorted([v for v in vids.values() if v["commentCount"] >= 10], key=lambda v: -v["commentCount"])[:N_CVID]
    nc = 0
    for v in hot:
        if v.get("comments") is not None:
            continue
        rows, cursor = [], 0
        for _ in range(C_PAGES):
            data = call("tiktok/app/v3/fetch_video_comments", f"爆款评论 {v['id']} 游标{cursor}", aweme_id=v["id"], cursor=cursor, count=50)
            if data is None:
                break
            cs = (data.get("comments") if isinstance(data, dict) else None) or []
            for c in cs:
                t = (c.get("text") or "").strip()
                if t:
                    rows.append({"text": t[:300], "likes": c.get("digg_count") or 0, "replies": c.get("reply_comment_total") or 0})
            if not (isinstance(data, dict) and data.get("has_more")) or not cs:
                break
            cursor = data.get("cursor") or (cursor + len(cs))
        v["comments"] = rows
        nc += len(rows)
        store.write_text(json.dumps(db, ensure_ascii=False), encoding="utf-8")
    print(f"评论区：{len(hot)} 条视频，新拉 {nc} 条评论；TikHub 累计 ${spent():.3f}")


if __name__ == "__main__":
    main()
