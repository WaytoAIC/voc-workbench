"""把页面上要用到的 TikTok 原视频拉回本机：<数据目录>/_content/videos/<视频ID>.mp4（+ 封面 .jpg）。页面在每个提到这条视频的地方，开头放原视频。

用法：VOC_DATA_DIR=<数据目录> python3 现场分析/_tools/tk_video.py [--max 80] [--ids id1,id2] [--dry-run]
- 拉哪些（不带 --ids 时）：品类爆款播放前 15、有评论区的爆款、行动卡里的参考视频、每个商品成交前 4 的带货视频、有评论的带货视频
- 怎么拉：TikHub tiktok/app/v3/fetch_one_video 取播放地址（约 $0.001 一次，记进取数台账），再从 TikTok 的 CDN 下载；已有的不重拉；单条超过 40MB 不下
- 视频是别人的作品：只放在本机给自己看和讲课用，不进 git（.gitignore 已排除），不要外发
"""
import json
import os
import pathlib
import sys
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fmcli  # noqa: E402

ARGS = sys.argv[1:]
if not os.environ.get("VOC_DATA_DIR"):
    sys.exit("先设 VOC_DATA_DIR（品线的数据目录）")
DATA = pathlib.Path(os.environ["VOC_DATA_DIR"]).expanduser()
OUT = DATA / "_content" / "videos"
OUT.mkdir(parents=True, exist_ok=True)
BUDGET = float(os.environ.get("TIKHUB_BUDGET_USD", "1"))
MAXN = int(ARGS[ARGS.index("--max") + 1]) if "--max" in ARGS else 80
DRY = "--dry-run" in ARGS
CAP = 40 * 1024 * 1024
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "Referer": "https://www.tiktok.com/"}


def jload(p, default=None):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def wanted():
    ids = {}

    def add(i, why):
        if i:
            ids.setdefault(str(i), []).append(why)
    hot, loop, content = jload(DATA / "hot.json", {}), jload(DATA / "loop.json", {}), jload(DATA / "content.json", {})
    for v in (hot.get("videos") or [])[:15]:
        add(v["id"], "爆款前 15")
    for v in hot.get("byVideo") or []:
        add(v["id"], "有评论区的爆款")
    for v in hot.get("videos") or []:
        if v.get("commentsPulled"):
            add(v["id"], "有评论区的爆款")
    for c in loop.get("cards") or []:
        for r in c.get("refs") or []:
            add(r["id"], "行动卡参考")
    for pid in content.get("order") or []:
        vs = content["products"][pid]["videos"]
        for v in vs[:4]:
            add(v["id"], "带货成交前 4")
        for v in vs:
            if v.get("comments"):
                add(v["id"], "带货有评论")
    return ids


def spent():
    if not fmcli.LEDGER.exists():
        return 0.0
    return sum((json.loads(l).get("usd") or 0) for l in fmcli.LEDGER.read_text(encoding="utf-8").splitlines() if '"tikhub"' in l)


def first_url(o):
    return next((u for u in ((o or {}).get("url_list") or []) if isinstance(u, str) and u.startswith("http")), None)


def fetch(url, dest, cap=CAP):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        n = int(r.headers.get("Content-Length") or 0)
        if n > cap:
            return f"太大（{n // 1024 // 1024}MB）"
        buf = r.read(cap + 1)
    if len(buf) > cap:
        return "太大"
    if len(buf) < 2000:
        return "内容太小，多半不是视频"
    dest.write_bytes(buf)
    return None


def to_jpeg(p):
    """TikTok 的封面多半是 HEIF（Chrome 打不开）：用系统自带的 sips 转成真 JPEG。没有 sips（非 macOS）就原样留着。"""
    import shutil
    import subprocess
    try:
        head = p.read_bytes()[:16]
    except OSError:
        return
    if b"ftyp" not in head or not shutil.which("sips"):
        return
    tmp = p.with_suffix(".tmp")
    r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "82", str(p), "--out", str(tmp)], capture_output=True)
    if r.returncode == 0 and tmp.exists():
        tmp.replace(p)


def main():
    ids = {i: ["指定"] for i in ARGS[ARGS.index("--ids") + 1].split(",")} if "--ids" in ARGS else wanted()
    todo = [i for i in ids if not (OUT / f"{i}.mp4").exists()][:MAXN]
    print(f"要用到的视频 {len(ids)} 条，本机已有 {len(ids) - len([i for i in ids if not (OUT / f'{i}.mp4').exists()])} 条，这次要拉 {len(todo)} 条；TikHub 已花 ${spent():.3f} / 预算 ${BUDGET}")
    if DRY:
        return
    home = pathlib.Path.home() / "dev/tikhub-eval"
    if not (home / "tikhub.py").exists():
        sys.exit("本机没有 TikHub 客户端（~/dev/tikhub-eval/tikhub.py）")
    sys.path.insert(0, str(home))
    import tikhub  # noqa: E402
    ok, fail, size = 0, [], 0
    for vid in todo:
        if spent() + 0.001 > BUDGET:
            print("TikHub 预算用完，停")
            break
        res = tikhub.call("tiktok/app/v3/fetch_one_video", aweme_id=vid)
        good = bool(res.get("ok"))
        fmcli.log({"source": "tikhub", "tool": "fetch_one_video", "args": {"aweme_id": vid}, "usd": 0.001 if good else 0, "ok": good, "note": f"取视频地址 {vid}"})
        d = (res.get("data") or {}) if good else {}
        aw = d.get("aweme_detail") or (d.get("aweme_details") or [None])[0] or d
        video = (aw or {}).get("video") or {}
        url = first_url(video.get("play_addr")) or first_url(video.get("play_addr_h264")) or first_url(video.get("download_addr"))
        if not url:
            fail.append((vid, "没拿到播放地址" if good else str(res.get("error"))[:60]))
            continue
        try:
            err = fetch(url, OUT / f"{vid}.mp4")
        except Exception as e:
            err = str(e)[:60]
        if err:
            fail.append((vid, err))
            continue
        ok += 1
        size += (OUT / f"{vid}.mp4").stat().st_size
        cov = first_url(video.get("cover")) or first_url(video.get("origin_cover"))
        if cov:
            try:
                fetch(cov, OUT / f"{vid}.jpg", cap=3 * 1024 * 1024)
                to_jpeg(OUT / f"{vid}.jpg")
            except Exception:
                pass
        time.sleep(0.3)
    total = sum(p.stat().st_size for p in OUT.glob("*.mp4"))
    print(f"拉回 {ok} 条（{size / 1024 / 1024:.0f}MB），失败 {len(fail)} 条；本机共 {len(list(OUT.glob('*.mp4')))} 条视频、{total / 1024 / 1024:.0f}MB；TikHub 累计 ${spent():.3f}")
    for vid, why in fail[:12]:
        print(f"  没拉到 {vid}：{why}")


if __name__ == "__main__":
    main()
