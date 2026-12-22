"""卖家精灵直连拉数据：拉详情和评论，可直接并进 data.json（周度增量用）。

用法：python3 现场分析/_tools/ss_pull.py <ASIN> [--pages 10] [--limit 100] [--no-detail] [--merge] [--new-only] [--json]
- 直连卖家精灵 MCP v2：地址和 key 读 Hermes voc 配置的 mcp_servers.sellersprite（key 不打印）；配置里还是 v1 地址
  https://mcp.sellersprite.com/mcp（2026-12-08 下线）时自动改连 https://mcp.sellersprite.com/v2/mcp，key 不用换。
  先 initialize 拿会话再 tools/call，返回按 SSE 解
- 两个工具：asin_detail（详情，asins 只传这一个）；asin_review_list（评论，按日期倒序，一页 --limit 条，默认 100 = 上限，offset 翻页）
- 每次调用最多试 3 次：网络错误 / 5xx / 限流 / 卖家精灵标了可重试的才重试，参数错误不重试；
  扣费以返回体 billing.chargedUnits 为准（报错和空结果不扣）
- 不带 --merge：结果写 现场分析/<ASIN>/detail.raw.json、reviews-<页>.raw.json（JSON-RPC 原始响应；给 Agent 按 SKILL.md 建 data.json 用），评论不足一页就提前停
- --merge：拉到的东西直接并进 现场分析/<ASIN>/data.json（没有就按 data.schema.json 建骨架）：
    · 新评论 zh / tags 留空，等 tag.py 打标；已有的评论（同日期 + 星级 + 原话）不重复写；新评论排在最前
    · 旧库里 Agent 手工整理过的评论（原话被压缩 / 截断，没有 title 字段）：同日期 + 同星级、且旧文本的实词一半以上出现在真原话里，就认作同一条，
      顺手把原话换成真原文并补 title（zh / tags / id 不动），pulled.lastPull.upgraded 记条数
    · product（品牌 / 标题 / 价格 / 评分 / 评分数 / 类目排名 / 父体 / 主图）按详情更新，已填的中文 name 不动
    · pulled.calls / pulled.units 累加，pulled.lastPull 记这次拉了几页、新增几条、采集状态；stars 重算
    · 没有星级或日期的评论（v2 允许 star 为 null）不并入，lastPull.skipped 记条数
    · 原始返回留在 现场分析/<ASIN>/_raw/（不进 git）
- --new-only：卖家精灵按日期倒序分页，一页里全是已有评论就停（周度增量通常 1 页；配合 --pages 设上限）
- --json：结尾多打一行 JSON {"asin","calls","units","pages","new","upgraded","total","detail","status","skipped","errors"} 给 weekly.py 读
- 最后打印实际调用次数和扣费单位，算在用户确认的预算里
- 评论时间 t：v2 给 yyyy-MM-dd，换成北京时间当天 0 点的毫秒（和 v1 存进 data.json 的 t 同一口径，去重才对得上）
- 环境变量：VOC_DATA_DIR 换数据目录（默认和别的脚本同一个，见 voccfg.data_dir）；VOC_SS_STUB=<目录> 用已存的 *.raw.json 代替联网（测试）
"""
import datetime as dt
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import voccfg  # noqa: E402

CFG = pathlib.Path.home() / ".hermes/profiles/voc/config.yaml"
STUB = pathlib.Path(os.environ["VOC_SS_STUB"]) if os.environ.get("VOC_SS_STUB") else None   # 测试用：从这个目录读已存的 *.raw.json，不联网
ARGS = sys.argv[1:]
if not ARGS or ARGS[0].startswith("-"):
    sys.exit(__doc__)
ROOT = voccfg.data_dir(HERE)
asin = ARGS[0].upper()
pages = int(ARGS[ARGS.index("--pages") + 1]) if "--pages" in ARGS else 10
LIMIT = max(1, min(100, int(ARGS[ARGS.index("--limit") + 1]))) if "--limit" in ARGS else 100   # asin_review_list 一次最多 100 条
MERGE, NEW_ONLY, AS_JSON, NO_DETAIL = "--merge" in ARGS, "--new-only" in ARGS, "--json" in ARGS, "--no-detail" in ARGS
out = ROOT / asin
raw_dir = out / "_raw" if MERGE else out
raw_dir.mkdir(parents=True, exist_ok=True)

V1_URL, V2_URL = "https://mcp.sellersprite.com/mcp", "https://mcp.sellersprite.com/v2/mcp"
PROTOCOL = "2025-03-26"
MAX_OFFSET = 5000                                                   # asin_review_list 的 offset 上限
DETAIL_FIELDS = ["asin", "title", "brand", "price", "rating", "reviewCount", "bsr", "bsrLabel", "subcategories",
                 "seller", "parentAsin", "availableDate", "imageUrl", "zoomImageUrl"]   # 不点名只回默认字段，可能缺主图 / 子类目排名
BJ = dt.timezone(dt.timedelta(hours=8))
STATUS_HINT = {"NOT_COLLECTED": "卖家精灵还没采过这个父体的评论，过一阵再拉", "FETCHING": "卖家精灵正在采这个父体的评论，过一阵再拉",
               "PARTIAL": "卖家精灵只采了一部分评论", "STALE": "卖家精灵的评论覆盖日期落后超过 30 天"}

m = re.search(r"sellersprite:[^\n]*\n(?:\s*#[^\n]*\n)*\s+url: (\S+)[^\n]*\n\s+headers:[^\n]*\n\s+secret-key: (\S+)",   # 行尾注释、url 上方的注释行都认
              CFG.read_text(encoding="utf-8") if CFG.exists() else "")
if not m and not STUB:
    sys.exit("找不到卖家精灵 key：~/.hermes/profiles/voc/config.yaml 的 mcp_servers.sellersprite")
URL, KEY = (m.group(1).strip("'\""), m.group(2).strip("'\"")) if m else ("", "")
calls, units, errors, UPG, SKIPPED = 0, 0, [], 0, 0
SID, RID = None, 0


def say(*a):
    print(*a, file=sys.stderr if AS_JSON else sys.stdout)


if URL.rstrip("/") == V1_URL:
    say(f"  配置里还是卖家精灵 v1 地址（2026-12-08 下线），这次改连 {V2_URL}；请把 config.yaml 的 url 改成它，key 不用换")
    URL = V2_URL


# ---------- 卖家精灵 MCP v2：握手、调用、解返回 ----------
class Fail(Exception):
    """一次调用失败；retry=True 才值得再试。"""

    def __init__(self, msg, retry):
        super().__init__(msg)
        self.retry = retry


def post(payload):
    hdr = {"secret-key": KEY, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if SID:
        hdr["Mcp-Session-Id"] = SID
    if payload.get("method") != "initialize":
        hdr["MCP-Protocol-Version"] = PROTOCOL
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(), headers=hdr)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.headers.get("Mcp-Session-Id"), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, None, e.read().decode("utf-8", "replace")


def messages(body):
    """响应体 → JSON-RPC 消息列表：纯 JSON 和 SSE（event: message / data: {...}）都认。"""
    body = (body or "").strip()
    if not body:
        return []
    if body[0] in "{[":
        v = json.loads(body)
        return v if isinstance(v, list) else [v]
    msgs, buf = [], []
    for line in body.splitlines():
        if line.startswith("data:"):
            buf.append(line[5:].strip())
        elif not line.strip() and buf:
            msgs.append(json.loads("\n".join(buf)))
            buf = []
    if buf:
        msgs.append(json.loads("\n".join(buf)))
    return msgs


def open_session():
    global SID, RID
    SID = None
    RID += 1
    st, sid, _ = post({"jsonrpc": "2.0", "id": RID, "method": "initialize",
                       "params": {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "voc-agent", "version": "2"}}})
    if st != 200:
        raise Fail(f"握手 HTTP {st}", st >= 500 or st == 429)
    SID = sid
    post({"jsonrpc": "2.0", "method": "notifications/initialized"})


def result(msg):
    """一条 JSON-RPC 消息 → (数据 dict 或 None, 扣了几个单位, Fail 或 None)。成功体 = content[0] 数据 + content[1] billing。"""
    if "error" in msg:
        e = msg.get("error") or {}
        return None, 0, Fail(f"rpc_error {e.get('code')}: {e.get('message')}", False)
    res = msg.get("result") or {}
    parts = []
    for c in res.get("content") or []:
        if c.get("type") == "text":
            try:
                parts.append(json.loads(c.get("text") or ""))
            except ValueError:
                parts.append(c.get("text"))
    sc = res.get("structuredContent")
    bill = next((p["billing"] for p in parts if isinstance(p, dict) and set(p) == {"billing"}), None)
    if bill is None and isinstance(sc, dict) and isinstance(sc.get("billing"), dict):
        bill = sc["billing"]
    charged = int((bill or {}).get("chargedUnits") or 0)
    if res.get("isError"):
        e = (sc.get("error") if isinstance(sc, dict) else None) or next(
            (p["error"] for p in parts if isinstance(p, dict) and isinstance(p.get("error"), dict)), None) or {}
        msg_text = e.get("message") or json.dumps(parts, ensure_ascii=False)[:200]
        return None, charged, Fail(f"{e.get('code') or '报错'}: {msg_text}", bool(e.get("retryable")))
    data = sc if isinstance(sc, dict) else next((p for p in parts if isinstance(p, dict) and set(p) != {"billing"}), None)
    if not isinstance(data, dict):
        return None, charged, Fail("返回体里没有数据", False)
    return data, charged, None


def call(name, args, fname):
    """调一个工具：成功返回数据 dict；不成（或不该重试的报错）记进 errors 返回 None。原始响应存 <raw_dir>/<fname>（STUB 时从 STUB/<fname> 读）。"""
    global calls, units, SID, RID
    if STUB:
        f = STUB / fname
        if not f.exists():
            errors.append(fname)
            return None
        msgs = messages(f.read_text(encoding="utf-8"))
        data, charged, err = result(msgs[0] if msgs else {})
        units += charged
        if err:
            say(f"  {fname} 失败：{err}")
            errors.append(fname)
            return None
        calls += 1
        return data
    last = ""
    for attempt in range(3):
        try:
            if not SID:
                open_session()
            RID += 1
            st, _, body = post({"jsonrpc": "2.0", "id": RID, "method": "tools/call", "params": {"name": name, "arguments": args}})
            if st == 404:                                              # 会话过期：下一轮重新握手
                SID = None
                raise Fail("会话过期（HTTP 404）", True)
            if st != 200:
                raise Fail(f"HTTP {st}", st >= 500 or st == 429)
            msg = next((x for x in messages(body) if isinstance(x, dict) and ("result" in x or "error" in x)), None)
            if msg is None:
                raise Fail("响应里没有 JSON-RPC 结果", True)
            (raw_dir / fname).write_text(json.dumps(msg, ensure_ascii=False), encoding="utf-8")
            data, charged, err = result(msg)
            units += charged
            if err:
                raise err
            calls += 1
            return data
        except Fail as e:
            last = str(e)
            say(f"  {fname} 第 {attempt + 1} 次失败：{e}")
            if not e.retry:
                break
        except (OSError, ValueError) as e:                            # 网络错误 / 超时 / 返回不是 JSON
            last = f"{type(e).__name__}: {e}"
            say(f"  {fname} 第 {attempt + 1} 次失败：{last}")
        if attempt < 2:
            time.sleep(5 * (attempt + 1))
    (raw_dir / (fname + ".error")).write_text(last or "失败", encoding="utf-8")
    errors.append(fname)
    return None


# ---------- 原始返回 → data.json 的字段 ----------
def day_ms(day):
    """yyyy-MM-dd → 北京时间当天 0 点的 Unix 毫秒；认不出返回 None。"""
    try:
        return int(dt.datetime.strptime(str(day or "")[:10], "%Y-%m-%d").replace(tzinfo=BJ).timestamp() * 1000)
    except ValueError:
        return None


def to_review(it):
    """v2 的一条评论 → data.json 的一行（不留 author）；没有星级或日期的返回 None，不并入。"""
    t, star = day_ms(it.get("date")), it.get("star")
    if t is None or star not in (1, 2, 3, 4, 5):
        return None
    sku = " · ".join(re.sub(r"^[A-Za-z ]+:\s*", "", s).strip() for s in (it.get("skus") or []) if s)
    content = re.sub(r"<br\s*/?>", "\n", it.get("content") or "").strip()
    title = (it.get("title") or "").strip()
    return {"star": int(star), "t": t, "sku": sku, "vine": bool(it.get("vine")), "verified": bool(it.get("purchased") or it.get("verified")),
            "title": title, "en": content or title, "zh": "", "tags": []}


def rkey(r):
    """去重键 = 星级 + 原话前 160 字（日期另比：旧库有的按天取整、和原始毫秒差 1 小时跨了天，所以按 tclose 容差比）"""
    en = re.sub(r"<br\s*/?>", " ", r.get("en") or "")
    return (int(r.get("star") or 0), re.sub(r"\s+", " ", en).strip()[:160].lower())


def tclose(a, b):
    return abs(int(a or 0) - int(b or 0)) <= 26 * 3600 * 1000


STOP = set("the and that this with have they were them from your very just also than then into been like will would could about there their what when which more some only even after over down these those onto".split())


def words(s):
    return {w for w in re.findall(r"[a-z']+", (s or "").lower()) if len(w) > 3 and w not in STOP}


def same_legacy(old, r):
    """旧库里手工压缩 / 截断过的评论 vs 真原话：同日期 + 同星级，且旧文本实词 ≥ 50% 出现在原话里（实测：重复的 ≥ 0.67，不同的 = 0）"""
    if not tclose(old.get("t"), r["t"]) or int(old.get("star") or 0) != r["star"]:
        return False
    a = words(old.get("en"))
    return bool(a) and len(a & words(r["en"])) / len(a) >= 0.5


class Matcher:
    """把拉到的评论对到 data.json 里已有的：先精确键，再按旧改写行兜底（一对一消耗）。"""

    def __init__(self, reviews):
        self.keys = {}
        for x in reviews:
            self.add(x)
        self.legacy = [x for x in reviews if "title" not in x]
        self.used = set()

    def add(self, r):
        self.keys.setdefault(rkey(r), []).append(int(r.get("t") or 0))

    def find(self, r, consume=True):
        if any(tclose(t, r["t"]) for t in self.keys.get(rkey(r), [])):
            return "same", None
        for i, old in enumerate(self.legacy):
            if i not in self.used and same_legacy(old, r):
                if consume:
                    self.used.add(i)
                return "legacy", old
        return "new", None


def to_product(dd, old):
    p = dict(old or {})
    sub = next((s for s in (dd.get("subcategories") or []) if isinstance(s, dict) and s.get("rank")), None)
    label, rank = (sub.get("label"), sub.get("rank")) if sub else (dd.get("bsrLabel"), dd.get("bsr"))
    launched = dd.get("availableDate")
    got = {"asin": dd.get("asin") or asin, "parent": dd.get("parentAsin"), "brand": dd.get("brand"),
           "seller": (dd.get("seller") or {}).get("name"), "title": dd.get("title"), "price": dd.get("price"),
           "rating": dd.get("rating"), "ratings": dd.get("reviewCount"),
           "bsr": (f"{label} 第 {rank} 名" if label else f"第 {rank} 名") if rank else None,
           "launched": launched[:10] if day_ms(launched) else None,
           "image": dd.get("zoomImageUrl") or dd.get("imageUrl")}
    for k, v in got.items():
        if v not in (None, "", -1.0):
            p[k] = v
    p.setdefault("name", (p.get("title") or asin)[:40])
    return p


def merge(detail, items):
    path = out / "data.json"
    d = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "role": "竞品", "product": {"asin": asin}, "pulled": {}, "stars": {}, "reviews": [], "events": [],
        "tagsNeg": [], "tagsPos": [], "problems": [], "praises": [], "summary": "", "insight": ""}
    if d.get("demo") or (d.get("pulled") or {}).get("source") == "演示数据":
        say("这是演示数据，不往里并")
        return 0
    if detail:
        d["product"] = to_product(detail, d.get("product"))
    mt = Matcher(d["reviews"])
    global UPG
    fresh, upgraded = [], 0
    for it in items:
        r = to_review(it)
        if r is None:
            continue
        kind, old = mt.find(r)
        if kind == "same":
            continue
        if kind == "legacy":   # 旧改写行：换成真原话，补 title；zh / tags / id 不动
            old["en"], old["title"] = r["en"], r["title"]
            mt.add(old)
            upgraded += 1
            continue
        mt.add(r)
        fresh.append(r)
    fresh.sort(key=lambda r: -r["t"])
    d["reviews"] = fresh + d["reviews"]
    vine = sum(1 for r in d["reviews"] if r.get("vine"))
    old = d.get("pulled") or {}
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    d["pulled"] = {**old, "at": now, "source": "卖家精灵", "calls": int(old.get("calls") or 0) + calls,
                   "units": int(old.get("units") or 0) + units, "total": len(d["reviews"]), "vine": vine, "analyzed": len(d["reviews"]) - vine,
                   "lastPull": {"at": now, "new": len(fresh), "upgraded": upgraded, "calls": calls, "units": units, "pages": got_pages,
                                "stopped": stop_reason, "status": status, "skipped": SKIPPED}}
    d["stars"] = {}
    for r in d["reviews"]:
        d["stars"][str(r["star"])] = d["stars"].get(str(r["star"]), 0) + 1
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    UPG = upgraded
    return len(fresh)


known = Matcher([])
if MERGE and NEW_ONLY and (out / "data.json").exists():
    known = Matcher(json.loads((out / "data.json").read_text(encoding="utf-8")).get("reviews", []))

detail = None
if not NO_DETAIL:
    dd = call("asin_detail", {"marketplace": "US", "asins": [asin], "includeFields": DETAIL_FIELDS}, "detail.raw.json")
    detail = next((x for x in (dd or {}).get("items") or [] if isinstance(x, dict) and x.get("resultStatus") != "no_data"), None)
    say("商品详情：", "成功" if detail else ("卖家精灵没有这个 ASIN 的详情" if dd else "失败"))
items, got_pages, stop_reason, status = [], 0, "拉完", None
for page in range(1, pages + 1):
    offset = (page - 1) * LIMIT
    if offset > MAX_OFFSET:
        stop_reason = f"到了卖家精灵翻页上限（offset {MAX_OFFSET}）"
        break
    # 2026-12-10：卖家精灵评论接口改了参数名（sort/offset/limit → sortField/sortOrder/page/size），旧参数会报 INVALID_ARGUMENT
    d = call("asin_review_list", {"marketplace": "US", "asin": asin, "sortField": "DATE", "sortOrder": "DESC", "page": page, "size": LIMIT},
             f"reviews-{page}.raw.json")
    rows = (d or {}).get("reviews") or []
    if d:
        got_pages += 1
        status = d.get("collectionStatus") or status
    items += rows
    revs = [r for r in map(to_review, rows) if r]
    new_here = sum(1 for r in revs if known.find(r)[0] == "new") if NEW_ONLY else len(revs)
    say(f"评论第 {page} 页：{len(rows) if d else '失败'}" + (f"（新 {new_here}）" if NEW_ONLY and d else ""))
    if d and len(rows) < LIMIT:
        break
    if NEW_ONLY and d and new_here == 0:
        stop_reason = "这一页全是已有评论"
        break
    if page == pages and d and int(d.get("totalStoredReviewCount") or 0) > offset + len(rows):
        stop_reason = f"到了 --pages {pages} 上限"
if status in STATUS_HINT:
    say(f"  评论采集状态 {status}：{STATUS_HINT[status]}")
SKIPPED = sum(1 for it in items if to_review(it) is None)
if SKIPPED:
    say(f"  {SKIPPED} 条评论没有星级或日期，没并入")
new = merge(detail, items) if MERGE else None
say(f"完成：实际调用卖家精灵 {calls} 次、扣 {units} 单位，拿到评论 {len(items)} 条"
    + (f"，新增 {new} 条并进 data.json，旧行换真原话 {UPG} 条（{stop_reason}）" if MERGE else "") + f" → {out}")
if AS_JSON:
    print(json.dumps({"asin": asin, "calls": calls, "units": units, "pages": got_pages, "new": new, "upgraded": UPG, "total": len(items),
                      "detail": bool(detail), "status": status, "skipped": SKIPPED, "errors": errors}, ensure_ascii=False))
