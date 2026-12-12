"""TikTok Shop 商品卡评论：FastMoss 直拉，可直接并进 data.json（和 ss_pull.py 对亚马逊做的事一样）。

用法：VOC_DATA_DIR=<品线数据目录> python3 现场分析/_tools/fm_pull.py <商品ID> [--pages 30] [--merge] [--new-only]
                                    [--name 中文名] [--brand 店铺] [--role 自家|竞品] [--meta 商品信息.json] [--json]
- 工具：product_review_list，按评论时间倒序（create_time desc），一页 10 条 = 1 点。按时间拉才能算占比；按星级拉的只能当差评清单。
- 不带 --merge：只把原始返回存到 <数据目录>/<商品ID>/_raw/reviews-p<页>.json
- --merge：并进 <商品ID>/data.json（没有就建骨架）：
    · 每条评论：star / t（毫秒）/ sku（款式原文）/ en（原话）/ rid（平台评论 ID，去重用）/ src="tk_shop" / likes
    · 只打星没写字的评论不进 reviews（打不了标），只计进 stars 和 pulled.noText
    · product：asin 字段放商品 ID（字段名沿用亚马逊版，脚本不用改），platform="tiktok"，其余从 --meta 或已有值带
    · pulled.calls / pulled.units 累加，pulled.lastPull 记这次拉了几页、新增几条、为什么停，pulled.platformTotal = 平台上的评论总数
- --new-only：一页里全是已有评论就停（周度增量通常 1 页）
- 预算和记账在 fmcli.py：超过 FM_BUDGET 会停下来，不会悄悄多花。
"""
import datetime as dt
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fmcli  # noqa: E402

ARGS = sys.argv[1:]
if not ARGS or ARGS[0].startswith("-"):
    sys.exit(__doc__)
if not os.environ.get("VOC_DATA_DIR"):
    sys.exit("先设 VOC_DATA_DIR（品线的数据目录），避免写错地方")
ROOT = pathlib.Path(os.environ["VOC_DATA_DIR"]).expanduser()


def opt(name, default=None):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else default


pid = ARGS[0].strip()
if not (pid.isalnum() and 6 <= len(pid) <= 24):
    sys.exit(f"商品 ID 不对：{pid}")
PAGES = int(opt("--pages", "30"))
MERGE, NEW_ONLY, AS_JSON = "--merge" in ARGS, "--new-only" in ARGS, "--json" in ARGS
out = ROOT / pid
raw = out / "_raw"
raw.mkdir(parents=True, exist_ok=True)
dp = out / "data.json"
d = json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else {"product": {"asin": pid}, "reviews": []}
known = {r.get("rid") for r in d.get("reviews", []) if r.get("rid")}
known |= set((d.get("pulled") or {}).get("noTextIds") or [])

res = {"asin": pid, "calls": 0, "units": 0, "pages": 0, "new": 0, "noText": 0, "total": None, "status": "", "errors": []}
fresh, fresh_empty = [], []
for page in range(1, PAGES + 1):
    args = {"filter": {"product_id": pid}, "orderby": [{"field": "create_time", "order": "desc"}], "page": page, "pagesize": 10}
    try:
        data, err = fmcli.call("product_review_list", args, note=f"评论 {pid} p{page}")
    except fmcli.BudgetExceeded as e:
        res["status"] = "预算用完"
        res["errors"].append(str(e))
        break
    if err:
        res["status"] = "出错"
        res["errors"].append(err[:200])
        break
    res["calls"] += 1
    res["units"] += 1
    res["pages"] = page
    (raw / f"reviews-p{page}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    rows = data.get("reviews") or []
    res["total"] = data.get("total_review_count", res["total"])
    page_new = 0
    for r in rows:
        rid = str(r.get("review_id") or "")
        if not rid or rid in known:
            continue
        known.add(rid)
        page_new += 1
        text = (r.get("review_text") or "").strip()
        star = r.get("rating")
        t = r.get("review_timestamp_ms") or (int(dt.datetime.fromisoformat(r["review_date"]).timestamp() * 1000) if r.get("review_date") else None)
        if not isinstance(star, int) or not t:
            continue
        if not text:
            fresh_empty.append({"rid": rid, "star": star})
            continue
        fresh.append({"rid": rid, "star": star, "t": t, "sku": (r.get("sku_variant_text") or "").strip(), "en": text, "zh": "", "tags": [],
                      "src": "tk_shop", "likes": r.get("like_count") or 0})
    if len(rows) < 10:
        res["status"] = "拉到底了"
        break
    if NEW_ONLY and page_new == 0:
        res["status"] = "这一页全是已有的，停"
        break
    time.sleep(0.4)
else:
    res["status"] = f"到页数上限 {PAGES}"

res["new"], res["noText"] = len(fresh), len(fresh_empty)
if MERGE:
    meta = json.loads(pathlib.Path(opt("--meta")).read_text(encoding="utf-8")) if opt("--meta") else {}
    pr = d.setdefault("product", {})
    pr["asin"] = pid
    pr["platform"] = "tiktok"
    for k, v in meta.items():
        if v not in (None, "") and (k != "name" or not pr.get("name")):
            pr[k] = v
    if opt("--name"):
        pr["name"] = opt("--name")
    if opt("--brand"):
        pr["brand"] = opt("--brand")
    d["role"] = opt("--role") or d.get("role") or "竞品"
    d["reviews"] = sorted(fresh + d.get("reviews", []), key=lambda r: -r["t"])
    pu = d.setdefault("pulled", {})
    pu["source"] = "FastMoss product_review_list（TikTok Shop 商品卡评论，按时间倒序）"
    pu["calls"] = pu.get("calls", 0) + res["calls"]
    pu["units"] = pu.get("units", 0) + res["units"]
    pu["at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    pu["platformTotal"] = res["total"]
    pu["noTextIds"] = sorted(set(pu.get("noTextIds") or []) | {x["rid"] for x in fresh_empty})
    pu["noText"] = len(pu["noTextIds"])
    pu["noTextStars"] = {str(s): (pu.get("noTextStars") or {}).get(str(s), 0) + sum(1 for x in fresh_empty if x["star"] == s) for s in range(1, 6)}
    pu["lastPull"] = {"at": pu["at"], "pages": res["pages"], "new": res["new"], "noText": res["noText"], "status": res["status"]}
    stars = {str(s): sum(1 for r in d["reviews"] if r.get("star") == s) + pu["noTextStars"][str(s)] for s in range(1, 6)}
    d["stars"] = stars
    dp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    res["count"] = len(d["reviews"])

print(f"{pid}：拉了 {res['pages']} 页（{res['units']} 点），有字的新评论 {res['new']} 条，只打星 {res['noText']} 条，平台总数 {res['total']}；{res['status']}"
      + (f"；出错：{res['errors'][0]}" if res["errors"] else ""))
print(f"FastMoss 台账累计 {fmcli.spent()} 点 / 预算 {fmcli.BUDGET} 点")
if AS_JSON:
    print(json.dumps(res, ensure_ascii=False))
