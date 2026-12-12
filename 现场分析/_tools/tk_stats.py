"""快圈读回：一条已经发出去的 TikTok 视频，现在的播放、点赞、评论、分享、收藏是多少。

用法（命令行）：python3 现场分析/_tools/tk_stats.py <视频ID或链接> [...]
给服务端用：read(ids) → [{id, ok, plays, likes, comments, shares, saves, desc, created}]
- 走 TikHub tiktok/app/v3/fetch_one_video，约 $0.001 一条，记进取数台账；累计超过 TIKHUB_BUDGET_USD（默认 1）就拒绝，先问人
- 只读数字，不下载视频
- 判断不在这里做：拿这组数字和对标品带货视频的中位数比，在 loopstate.fast_verdict
"""
import json
import os
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fmcli  # noqa: E402

BUDGET = float(os.environ.get("TIKHUB_BUDGET_USD", "1"))
PRICE = 0.001


class NoClient(RuntimeError):
    pass


def spent():
    if not fmcli.LEDGER.exists():
        return 0.0
    n = 0.0
    for line in fmcli.LEDGER.read_text(encoding="utf-8").splitlines():
        if '"tikhub"' in line:
            try:
                n += json.loads(line).get("usd") or 0
            except json.JSONDecodeError:
                pass
    return n


def vid_of(s):
    m = re.search(r"/video/(\d{15,22})", str(s)) or re.fullmatch(r"\s*(\d{15,22})\s*", str(s))
    return m.group(1) if m else None


def read(ids, call=None):
    """call 留给测试注入；正式走本机的 TikHub 客户端。"""
    ids = [i for i in (vid_of(x) for x in ids) if i]
    if call is None:
        home = pathlib.Path.home() / "dev/tikhub-eval"
        if not (home / "tikhub.py").exists():
            raise NoClient("本机没有 TikHub 客户端（~/dev/tikhub-eval/tikhub.py）")
        sys.path.insert(0, str(home))
        import tikhub  # noqa: E402
        call = tikhub.call
    out = []
    for vid in ids:
        if spent() + PRICE > BUDGET:
            out.append({"id": vid, "ok": False, "error": f"TikHub 已花 ${spent():.3f}，到预算 ${BUDGET:g} 了：先问人"})
            continue
        res = call("tiktok/app/v3/fetch_one_video", aweme_id=vid)
        good = bool(res.get("ok"))
        fmcli.log({"source": "tikhub", "tool": "fetch_one_video", "args": {"aweme_id": vid}, "usd": PRICE if good else 0, "ok": good, "note": f"快圈读回 {vid}"})
        d = (res.get("data") or {}) if good else {}
        aw = d.get("aweme_detail") or (d.get("aweme_details") or [None])[0] or d
        s = (aw or {}).get("statistics") or {}
        if not good or not s:
            out.append({"id": vid, "ok": False, "error": "没读到这条视频（删了、私密，或者编号不对）" if good else str(res.get("error"))[:80]})
            continue
        out.append({"id": vid, "ok": True, "plays": s.get("play_count") or 0, "likes": s.get("digg_count") or 0, "comments": s.get("comment_count") or 0,
                    "shares": s.get("share_count") or 0, "saves": s.get("collect_count") or 0, "desc": (aw.get("desc") or "").strip()[:160], "created": aw.get("create_time")})
        time.sleep(0.25)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for r in read(sys.argv[1:]):
        print(json.dumps(r, ensure_ascii=False))
    print(f"TikHub 累计 ${spent():.3f} / ${BUDGET:g}")
