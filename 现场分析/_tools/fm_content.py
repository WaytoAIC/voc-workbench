"""TikTok 内容侧取数：每个 TikTok 商品的带货视频榜、口播脚本、视频评论区。原始返回存到 <数据目录>/_content/，content.py 再把它算成 content.json。

用法：VOC_DATA_DIR=<品线数据目录> python3 现场分析/_tools/fm_content.py [--scripts N] [--comment-videos 6] [--no-comments] [--dry-run]
- 视频榜：FastMoss product_video_list，近 90 天，按成交额 Top10 + 按播放 Top10（各 1 点；_content/ 里已有就不重拉）
- 口播脚本：FastMoss video_script_info，默认不拉（--scripts N 才拉成交额前 N 条 + 播放最高的 1 条）。实测一次约 4 点、没有口播的视频返回空也照扣，
  2026-12-10 拉了 15 条全是空的，白花约 60 点；带货短视频多数是字幕加音乐，文案（caption）在视频榜里已经有了
- 视频评论：TikHub tiktok/app/v3/fetch_video_comments（约 $0.001 一次），只拉评论数 > 0 的视频，每个商品最多 M 条视频、每条一页（30 条）
  FastMoss 没有视频评论接口，所以这一步要本机有 TikHub key（~/dev/tikhub-eval/.env）；没有就跳过，页面会写「没有内容评论」
- 预算：FastMoss 走 fmcli 的台账和上限；TikHub 花费也记进同一本台账（source=tikhub）
"""
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fmcli  # noqa: E402

ARGS = sys.argv[1:]
if not os.environ.get("VOC_DATA_DIR"):
    sys.exit("先设 VOC_DATA_DIR（品线的数据目录）")
DATA = pathlib.Path(os.environ["VOC_DATA_DIR"]).expanduser()
OUT = DATA / "_content"
OUT.mkdir(parents=True, exist_ok=True)


def opt(name, default):
    return int(ARGS[ARGS.index(name) + 1]) if name in ARGS else default


N_SCRIPT, N_CVID, DRY, NO_COMMENTS = opt("--scripts", 0), opt("--comment-videos", 6), "--dry-run" in ARGS, "--no-comments" in ARGS
NO_SCRIPTS = "--no-scripts" in ARGS      # 口播脚本默认不拉：一次约 4 点，带货短视频多数没有口播，空结果也扣点。要拉就显式 --scripts N
TIKHUB_BUDGET = float(os.environ.get("TIKHUB_BUDGET_USD", "1"))


def jload(p):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def tk_products():
    out = []
    for p in sorted(DATA.glob("*/data.json")):
        d = jload(p) or {}
        if (d.get("product") or {}).get("platform") == "tiktok":
            out.append((p.parent.name, (d.get("product") or {}).get("name") or p.parent.name))
    return out


def videos(pid, field):
    f = OUT / f"videos-{pid}-{field}.json"
    d = jload(f)
    if d is None and not DRY:
        d, err = fmcli.call("product_video_list", {"filter": {"product_id": pid, "time_range_days": 90}, "orderby": [{"field": field, "order": "desc"}], "pagesize": 10},
                            note=f"带货视频 {pid} 按 {field}")
        if err:
            print(f"  视频榜 {pid}/{field} 失败：{err[:120]}")
            return []
        f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return (d or {}).get("videos") or []


def script(vid):
    f = OUT / f"script-{vid}.json"
    d = jload(f)
    if d is None and not DRY:
        d, err = fmcli.call("video_script_info", {"video_id": vid}, note=f"口播脚本 {vid}")
        if err:
            print(f"  脚本 {vid} 失败：{err[:120]}")
            d = {"error": err[:200]}
        f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


_tikhub = None


def tikhub():
    global _tikhub
    if _tikhub is None:
        home = pathlib.Path.home() / "dev/tikhub-eval"
        if not (home / "tikhub.py").exists() or not ((home / ".env").exists() or os.environ.get("TIKHUB_API_KEY")):
            _tikhub = False
        else:
            sys.path.insert(0, str(home))
            import tikhub as _t  # noqa: E402
            _tikhub = _t
    return _tikhub


def tikhub_spent():
    if not fmcli.LEDGER.exists():
        return 0.0
    return sum((json.loads(l).get("usd") or 0) for l in fmcli.LEDGER.read_text(encoding="utf-8").splitlines() if '"tikhub"' in l)


def comments(vid):
    f = OUT / f"comments-{vid}.json"
    d = jload(f)
    if d is not None or DRY or NO_COMMENTS:
        return d
    t = tikhub()
    if not t:
        return None
    if tikhub_spent() + 0.001 > TIKHUB_BUDGET:
        print("  TikHub 预算用完，停")
        return None
    res = t.call("tiktok/app/v3/fetch_video_comments", aweme_id=vid, count=30, cursor=0)
    ok = bool(res.get("ok"))
    fmcli.log({"source": "tikhub", "tool": "fetch_video_comments", "args": {"aweme_id": vid}, "usd": 0.001 if ok else 0, "ok": ok, "note": f"视频评论 {vid}"})
    rows = t.normalize_comments(res["data"]) if ok else []
    for r in rows:                      # 不留评论人昵称
        r.pop("user", None)
    d = {"video_id": vid, "ok": ok, "comments": rows, "error": None if ok else str(res.get("error"))[:200]}
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    time.sleep(0.3)
    return d


def main():
    prods = tk_products()
    print(f"TikTok 商品 {len(prods)} 个；FastMoss 台账已用 {fmcli.spent()} 点 / 预算 {fmcli.BUDGET}")
    tot = {"videos": 0, "scripts": 0, "comments": 0}
    for pid, name in prods:
        try:
            by_gmv, by_play = videos(pid, "gmv"), videos(pid, "play_count")
        except fmcli.BudgetExceeded as e:
            print(e)
            break
        seen, union = set(), []
        for v in by_gmv + by_play:
            if v.get("video_id") and v["video_id"] not in seen:
                seen.add(v["video_id"])
                union.append(v)
        tot["videos"] += len(union)
        pick = [] if (NO_SCRIPTS or N_SCRIPT <= 0) else [v["video_id"] for v in by_gmv[:N_SCRIPT]] + [v["video_id"] for v in by_play[:1]]
        got = 0
        for vid in dict.fromkeys(pick):
            try:
                s = script(vid)
            except fmcli.BudgetExceeded as e:
                print(e)
                break
            got += 1 if s and not s.get("error") else 0
        tot["scripts"] += got
        cv = sorted([v for v in union if ((v.get("engagement_metrics") or {}).get("comment_count") or 0) > 0],
                    key=lambda v: -(v["engagement_metrics"]["comment_count"]))[:N_CVID]
        nc = 0
        for v in cv:
            c = comments(v["video_id"])
            nc += len((c or {}).get("comments") or [])
        tot["comments"] += nc
        print(f"  {name}：视频 {len(union)} 条（成交榜 {len(by_gmv)} / 播放榜 {len(by_play)}），脚本 {got} 条，有评论的视频 {len(cv)} 条、拉回评论 {nc} 条")
    print(f"合计：视频 {tot['videos']}，脚本 {tot['scripts']}，评论 {tot['comments']}；FastMoss 台账 {fmcli.spent()} 点，TikHub 约 ${tikhub_spent():.3f}")


if __name__ == "__main__":
    main()
