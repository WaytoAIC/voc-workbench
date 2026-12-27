"""VOC 工作台（亚马逊 + TikTok，多品线）本机服务。

用法：python3 工作台/serve.py [--port 8796]      # 浏览器打开 http://127.0.0.1:8796
这是 2026-12-10 从亚马逊版 VOC 工作台（~/Desktop/Amazon能力库/VOC分析，8790）拷出来另建的一套，原来那套不动。

和原版的区别：
  - 一个工作台放多条品线（lines.json 登记）。每条品线一份口径（品线/<名>/voc.config.json）+ 一个数据目录（品线/<名>/数据/）。
    页面左上角切换品线 = 带 ?line=<id> 重新打开；所有 /api/* 都认 line 参数，不带就是默认品线（lines.json 里第一条）。
  - 产品不只认亚马逊 ASIN：数据目录下任何 <ID>/data.json 都算一个产品，product.platform 写 amazon 或 tiktok（字段名仍叫 asin，放的是该平台的商品编号）。
  - 多了内容侧数据：品线/<名>/数据/content.json（带货视频、口播脚本、视频评论），页面「用户在看什么」用。
  - 飞书只碰两样：这条品线自己的「行动卡」表（loop_feishu.py，人填决定、脚本写依据），和自己的群（点了按钮才发，用这个 Agent 自己的机器人）。原版的表和群不碰。

页面打开时注入 VOC 常量：line / lines / config / products / dashboard / offsite / alexa / actions / jobcard / details / status / timeline / content / opps / hot / loop。
接口（都可带 ?line=）：/api/health /api/config /api/product?asin= /api/products /api/detail?asin= /api/status /api/timeline
                     /api/dashboard /api/alexa /api/actions /api/offsite /api/content /report/<ID> /img/<ID> /video/<视频ID> /cover/<视频ID> /api/agent
                     /api/loop（行动卡 + 人的决定）/api/eval?task=（评测集和得分）/api/page（整页数据）
                     / 和 /classic 是同一页：原来的页面结构 + 新版视觉（skin.css），加 ?skin=old 看原来的样子；/app 是五个页面的那一版
写（只写这条品线的数据目录）：POST /api/loop/op {id, op: decide|publish|review|reopen|note, fields}、/api/loop/topic（评论区的问题起成卡）、
                     /api/loop/fast {id, confirm:true}（读回快圈，调 TikHub，花钱）、/api/loop/recalc（只重算闭环）、/api/eval {task, id, human}
"""
import datetime
import hashlib
import http.server
import importlib.util
import json
import mimetypes
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
CODE = ROOT / "现场分析"
sys.path.insert(0, str(CODE))
sys.path.insert(0, str(CODE / "_tools"))
import voccfg  # noqa: E402
import loop_feishu  # noqa: E402
import loopstate  # noqa: E402
import evalset  # noqa: E402

PAGE = HERE / "index.html"                                             # 原来的页面结构（从亚马逊版改的那一页），所有品线的首页
SKIN = HERE / "skin.css"                                              # 新版视觉，套在原页面结构上（?skin=old 不套）
APP = HERE / "app.html"                                                # 五个页面的那一版：今天 / 声音 / 行动 / 内容 / 评测，在 /app，不是首页
LAST_SENT = {}                                                          # 最近一次发群的内容，防连点两下发两遍
WRITE_LOCK = threading.Lock()
JOBCARD = HERE / "jobcard.html"
HERMES = "http://127.0.0.1:8642"
HERMES_BIN = shutil.which("hermes") or str(pathlib.Path.home() / ".local/bin/hermes")
SENT_LOG = HERE / "sent.log"
PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8796
ORIGINAL = pathlib.Path.home() / "Desktop/Amazon能力库/VOC分析"          # 原版工作台：这套服务永远不读写它
PLATFORM_NAME = {"amazon": "亚马逊", "tiktok": "TikTok"}


def _json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _text(path):
    try:
        return pathlib.Path(path).read_text(encoding="utf-8")
    except OSError:
        return None


def _load_module(name, line_id, cfg_path, data_dir):
    """同一份脚本按品线各加载一份（脚本在模块顶层读口径和数据目录，所以加载时把环境变量指到这条品线）。"""
    old = {k: os.environ.get(k) for k in ("VOC_CONFIG", "VOC_DATA_DIR")}
    os.environ["VOC_CONFIG"], os.environ["VOC_DATA_DIR"] = str(cfg_path), str(data_dir)
    try:
        spec = importlib.util.spec_from_file_location(f"{name}__{line_id}", CODE / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class Line:
    def __init__(self, spec):
        self.id, self.name = spec["id"], spec["name"]
        self.spec = spec
        self.root = ROOT / spec["dir"]
        self.cfg_path = self.root / "voc.config.json"
        self.data = self.root / "数据"
        self.cfg = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.cfg["_path"] = str(self.cfg_path)
        self.own = ((self.cfg.get("own") or {}).get("asin") or "").upper()
        self.own_name = (self.cfg.get("own") or {}).get("name", "自家产品")
        self.fs = self.cfg.get("feishu") or {}
        self.group_id = self.fs.get("group_chat_id", "")
        self.group_name = self.fs.get("group_name", "VOC专项群")
        self.profile = (self.cfg.get("hermes") or {}).get("profile", "voctk")           # 这套工作台自己的 Agent；别退回亚马逊版的 voc
        self.demo = bool((self.cfg.get("workbench") or {}).get("demo", True))
        self.detail = _load_module("detail", self.id, self.cfg_path, self.data)

    # ---- 注入给页面的 ----
    def page_config(self):
        cfg = self.cfg
        return {"version": cfg.get("version"), "own": cfg.get("own"), "competitors": cfg.get("competitors", []), "demo": self.demo,
                "product": cfg.get("product", ""), "stages": cfg["stages"]["order"], "stageDesc": cfg["stages"].get("desc", {}),
                "contentStage": cfg["stages"].get("content_stage"),
                "tags": {"neg": [t for t in cfg["tags"]["neg"] if not t.startswith("_")], "pos": [t for t in cfg["tags"]["pos"] if not t.startswith("_")]},
                "owners": (cfg.get("owners") or {}).get("list", []),
                "feishu": {"wiki_url": self.fs.get("wiki_url", ""), "tables": self.fs.get("tables", {}), "table_names": self.fs.get("table_names", {}),
                           "group_name": self.group_name, "can_post": bool(self.group_id) and has_bot(self.profile), "group_set": bool(self.group_id),
                           "loop_url": (self.fs.get("loop") or {}).get("url", ""), "synced": (loopstate.load(self.data).get("feishu") or {}).get("at") if self.fs.get("loop") else None}}

    def platform(self, data):
        return ((data.get("product") or {}).get("platform") or "amazon").lower()

    def image(self, asin):
        d = self.data / asin
        return next((p for p in (d / "main.jpg", d / "main.webp", d / "main.png") if p.exists()), None)

    def summary(self, asin):
        d = self.data / asin
        if not (asin.isalnum() and (d / "data.json").exists()):
            return {"asin": asin, "exists": False}
        data = _json(d / "data.json") or {}
        voccfg.canonicalize(data, self.cfg)
        rv = [r for r in data.get("reviews", []) if not r.get("vine")]
        neg = data.get("tagsNeg", [])
        cnt = {}
        for r in rv:
            for x in r.get("tags", []):
                if x in neg:
                    cnt[x] = cnt.get(x, 0) + 1
        top = max(cnt.items(), key=lambda kv: kv[1]) if cnt else None
        pr = data.get("product", {})
        rep = d / "报告.html"
        now = datetime.date.today()
        last_t = max((r.get("t") or 0) for r in rv) if rv else 0
        ref = datetime.date.fromtimestamp(last_t / 1000) if last_t else now     # 「本周」= 数据最新一天往前 7 天
        new_rev = sum(1 for r in rv if r.get("t") and (ref - datetime.date.fromtimestamp(r["t"] / 1000)).days < 7)
        ev = [e for e in data.get("events", []) if e.get("date")]
        ev_ref = max((datetime.date.fromisoformat(e["date"]) for e in ev), default=None)
        in30 = lambda t: sum(1 for e in ev if e.get("type") == t and (ev_ref - datetime.date.fromisoformat(e["date"])).days < 30) if ev_ref else None
        drill = (data.get("calc") or {}).get("drill") or {}
        kidrows = [[s["sku"], s["n"], s["share"], s["negShare"],
                    sum(1 for e in ev if e.get("type") == "退货" and e.get("sku") == s["sku"]) if ev else None,
                    sum(1 for e in ev if e.get("type") == "换货" and e.get("sku") == s["sku"]) if ev else None,
                    (s.get("top") or [{}])[0].get("name", "—")] for s in drill.get("skus", []) if s.get("sku")][:8]
        plat = self.platform(data)
        return {"asin": asin, "exists": True, "report": rep.exists(), "updated": int(rep.stat().st_mtime) if rep.exists() else 0,
                "name": pr.get("name") or pr.get("title") or asin, "brand": pr.get("brand"), "rating": pr.get("rating"),
                "platform": plat, "platformName": PLATFORM_NAME.get(plat, plat), "price": pr.get("price"), "units28": pr.get("units28"),
                "n": len(rv), "neg": round(sum(1 for r in rv if r.get("star", 5) <= 3) / len(rv) * 100, 1) if rv else None,
                "top": [top[0], top[1]] if top else None, "own": asin == self.own or data.get("role") == "自家",
                "newRev": new_rev, "ret30": in30("退货"), "ex30": in30("换货"), "msg30": in30("买家消息"), "kidrows": kidrows,
                "photo": f"/img/{asin}?line={self.id}" if self.image(asin) else None,
                "pulledAt": (data.get("pulled") or {}).get("at"), "platformTotal": (data.get("pulled") or {}).get("platformTotal")}

    def analyzed(self):
        return sorted(d.parent.name for d in self.data.glob("*/data.json") if d.parent.name.isalnum() and not d.parent.name.startswith("_"))

    def products(self):
        """「我的产品」列表：products.json 的展示行 + 真实分析过的产品的数字；products.json 里没登记、但数据目录里有的产品自动补一行。"""
        out, seen = [], set()
        for r in (_json(self.root / "products.json") or {}).get("products", []):
            live = self.summary(r.get("asin", "").upper()) if r.get("asin") else {"exists": False}
            if live.get("exists"):
                seen.add(live["asin"])
                r = {k: v for k, v in r.items() if k not in ("demo", "ret", "retT", "negT", "rd", "todo")}
                r.update({"rating": live.get("rating") or r.get("rating"), "newRev": live.get("newRev"), "neg": live.get("neg"), "retN": live.get("ret30"), "ex": live.get("ex30"),
                          "kidrows": live.get("kidrows") or [], "pulledAt": live.get("pulledAt"), "n": live.get("n"),
                          "platform": live.get("platform"), "platformName": live.get("platformName"),
                          "issue": f"{live['top'][0]}（{live['top'][1]}/{live['n']} 条）" if live.get("top") else "—",
                          "report": f"/report/{live['asin']}" if live.get("report") else r.get("report"), "status": ["good", "已分析"]})
                if not r.get("photo") and live.get("photo"):
                    r["photo"] = live["photo"]
                if len(r["kidrows"]) > 1:
                    r["kids"] = len(r["kidrows"])
                out.append(r)
            elif self.demo or not r.get("demo"):
                r.setdefault("platform", "amazon")
                r.setdefault("platformName", PLATFORM_NAME["amazon"])
                out.append(r)
        ths = ["t-e", "t-f", "t-g", "t-c", "t-a", "t-b", "t-d"]
        auto = []
        for i, a in enumerate(x for x in self.analyzed() if x not in seen):
            s = self.summary(a)
            auto.append({"id": ("p" if s["own"] else "c") + a[-6:], "name": s["name"], "short": (s.get("brand") or s["name"])[:1].upper(), "th": ths[i % len(ths)], "asin": a,
                         "own": s["own"], "watch": True, "sku": "", "kids": len(s["kidrows"]) or None, "rating": s.get("rating") or "—", "rd": "",
                         "newRev": s.get("newRev"), "neg": s.get("neg"), "n": s.get("n"), "kidrows": s.get("kidrows") or [], "pulledAt": s.get("pulledAt"),
                         "platform": s["platform"], "platformName": s["platformName"], "photo": s.get("photo"), "price": s.get("price"), "units28": s.get("units28"),
                         "issue": f"{s['top'][0]}（{s['top'][1]}/{s['n']} 条）" if s.get("top") else "—",
                         "report": f"/report/{a}" if s.get("report") else None, "status": ["good", "已分析"] if s.get("top") else ["info", "还没打标"],
                         "vs": None if s["own"] else self.own_name})
        auto.sort(key=lambda r: (not r["own"], 0 if r["platform"] == "tiktok" else 1, -(r.get("n") or 0)))
        return out + auto

    def status(self):
        own = _json(self.data / self.own / "data.json") or {}
        asins = self.analyzed()
        comps = [a for a in self.cfg.get("competitors", []) if (self.data / a / "data.json").exists()]
        ev = own.get("events", [])
        ss_cfg = pathlib.Path.home() / ".hermes" / "profiles" / self.profile / "config.yaml"
        has_ss = ss_cfg.exists() and "sellersprite" in (_text(ss_cfg) or "")
        runs = []
        rp = self.data / "runs.jsonl"
        if rp.exists():
            for line in (_text(rp) or "").splitlines()[-12:]:
                try:
                    runs.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        plats = {}
        for a in asins:
            p = self.platform(_json(self.data / a / "data.json") or {})
            plats[p] = plats.get(p, 0) + 1
        draft = self.data / "weekly_draft.md"
        return {"demo": self.demo, "ownAsin": self.own, "analyzed": asins, "competitors": comps, "pulled": own.get("pulled") or {}, "check": (own.get("calc") or {}).get("check"),
                "events": {t: sum(1 for e in ev if e.get("type") == t) for t in ("退货", "换货", "买家消息")},
                "eventsNoted": sum(1 for e in ev if e.get("note")), "eventsRead": sum(1 for e in ev if e.get("real")),
                "alexa": (self.data / self.own / "alexa_compare.json").exists(), "offsite": bool(own.get("offsite")),
                "content": (self.data / "content.json").exists(), "platforms": plats, "fastmoss": bool(shutil.which("fastmoss")),
                "feishu": bool(self.fs.get("tables", {}).get("events")) and bool(self.fs.get("base")), "group": bool(self.group_id),
                "sellersprite": has_ss, "llm": bool(os.environ.get("VOC_LLM_KEY")), "hermesProfile": self.profile,
                "actionsAsOf": (_json(self.data / "actions.json") or {}).get("asOf"), "runs": list(reversed(runs)),
                "draft": _text(draft) or "",
                "draftAt": datetime.datetime.fromtimestamp(draft.stat().st_mtime).strftime("%Y-%m-%d %H:%M") if draft.exists() else None,
                "tags": {"neg": len([t for t in self.cfg["tags"]["neg"] if not t.startswith("_")]), "pos": len([t for t in self.cfg["tags"]["pos"] if not t.startswith("_")])}}

    def page_data(self):
        own = self.data / self.own
        d = _json(own / "data.json") or {}
        acts = _json(self.data / "actions.json")
        details = {}
        for a in self.analyzed():
            try:
                details[a] = self.detail.build(a, acts, self.own)
            except Exception as e:  # 一个产品的数据坏了不拖垮整页
                details[a] = {"asin": a, "exists": False, "error": str(e)}
        return {"line": {"id": self.id, "name": self.name, "tagline": self.spec.get("tagline", ""), "me": self.spec.get("me", self.name + "项目"),
                         "platforms": self.spec.get("platforms", ["amazon"]), "ownLabel": self.spec.get("ownLabel", "你的产品"),
                         "builtin": bool(self.spec.get("builtin"))},
                "lines": [{"id": l.id, "name": l.name, "platforms": l.spec.get("platforms", ["amazon"])} for l in LINES.values()],
                "config": self.page_config(), "products": self.products(),
                "dashboard": _json(own / "dashboard.json"), "offsite": d.get("offsite"), "alexa": _json(own / "alexa_compare.json"),
                "actions": acts, "jobcard": _text(JOBCARD), "details": details, "status": self.status(),
                "timeline": _json(self.data / "timeline.json"), "content": _json(self.data / "content.json"), "opps": _json(self.data / "opps.json"),
                "hot": _json(self.data / "hot.json"), "loop": self.loop(), "eval": self.eval_scores(), "spend": self.spend(),
                "videosLocal": sorted(p.stem for p in (self.data / "_content" / "videos").glob("*.mp4"))}

    # ---- 闭环：重算出来的卡 + 人的决定 ----
    def loop(self):
        raw = _json(self.data / "loop.json")
        if not raw:
            return raw
        return loopstate.apply(raw, loopstate.load(self.data), self.cfg, self.data, self.own)

    def card(self, cid):
        return next((c for c in ((self.loop() or {}).get("cards") or []) if c["id"] == cid), None)

    def eval_scores(self):
        if not (self.data / "_eval" / "sets.json").exists():
            return None
        try:
            return evalset.score(self.root)
        except Exception as e:
            return [{"error": str(e)}]

    def spend(self):
        """取数花了多少（整套工作台一本台账）。"""
        out = {"fastmoss": 0, "tikhub": 0.0, "sellersprite": 0}
        for line in (_text(ROOT / "取数台账.jsonl") or "").splitlines():
            try:
                j = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not j.get("ok"):
                continue
            if j.get("source") == "fastmoss":
                out["fastmoss"] += j.get("cost", 0)
            elif j.get("source") == "tikhub":
                out["tikhub"] += j.get("usd") or 0
            elif j.get("source") == "sellersprite":
                out["sellersprite"] += 1
        out["tikhub"] = round(out["tikhub"], 3)
        return out

    def recalc_loop(self):
        """只重算闭环这一步（不拉数据、不花取数的钱；起草和归类走订阅内的模型）。"""
        env = dict(os.environ)
        dot = ROOT / ".env"   # 仓库根目录的 .env（照 .env.example 填）
        if not env.get("VOC_LLM_KEY") and dot.exists():
            for ln in dot.read_text(encoding="utf-8").splitlines():
                if "=" in ln and not ln.lstrip().startswith("#"):
                    k, v = ln.split("=", 1)
                    env.setdefault(k.strip(), v.strip().strip("\"'"))
        sec = pathlib.Path.home() / ".config/ai-hub/secrets.env"
        if not env.get("VOC_LLM_KEY") and sec.exists():
            for ln in sec.read_text(encoding="utf-8").splitlines():
                if ln.startswith("ZAI_GLM_CODING_KEY="):
                    k = ln.split("=", 1)[1].strip().strip("\"'")
                    if k:
                        env.update({"VOC_LLM_API": "anthropic", "VOC_LLM_BASE": "https://open.bigmodel.cn/api/anthropic", "VOC_LLM_KEY": k, "VOC_LLM_MODEL": "glm-5.2"})
        r = subprocess.run([sys.executable, str(CODE / "loop.py"), str(self.root)], capture_output=True, text=True, env=env, timeout=300)
        return r.returncode == 0, (r.stdout or r.stderr).strip().splitlines()[-1:] or [""]

    def fast_baseline(self):
        c = _json(self.data / "content.json") or {}
        vids = sorted(v.get("plays") or 0 for v in ((c.get("products") or {}).get(self.own) or {}).get("videos", []))
        return {"medianPlays": vids[len(vids) // 2], "n": len(vids), "of": self.own_name + " 的带货视频"} if vids else {}

    def system(self):
        plats = "、".join(PLATFORM_NAME.get(p, p) for p in self.spec.get("platforms", ["amazon"]))
        return (
            f"你在「VOC 工作台（亚马逊 + TikTok）」的「问 Agent」面板里回答，当前品线是「{self.name}」（id：{self.id}，数据来自 {plats}）。"
            "先用 voc-workbench-tk 技能，按里面的文件地图、判定规则、追问表来。先给结论，再给依据（条数、占比、原话）。"
            f"这条品线的数据在 {self.data}：<商品ID>/data.json（评论，src = amazon 或 tk_shop）、content.json（带货视频）、hot.json（品类视频和评论区）、"
            f"loop.json（声音 → 行动、行动卡）、loop_state.json（人的决定）。行动卡的现状读 http://127.0.0.1:{PORT}/api/loop?line={self.id}（已经把人的决定叠好，带卡住和到期）。"
            f"口径在 {self.cfg_path}，引用以它为准。数字只引用脚本算好的，没有的就直说。"
            "回答控制在手机一屏内，用简单的 Markdown（加粗、列表）。"
            "权限三档：读和起草直接做；重算、每周运转（不拉数据）、给行动卡记备注、行动卡和飞书表同步（voc2 feishu），先说清要做什么、等用户说可以再做；"
            "花钱的取数（FastMoss、TikHub、卖家精灵）、替人采纳或复盘、改口径、发群消息、直接用 lark-cli 碰飞书，都不做，告诉用户怎么自己来。"
            f"绝对不要读写 {ORIGINAL}（那是另一套工作台）。"
            f"「{self.own_name}」{self.own} 是这条品线的对标品，说「对标品」，不说「我们的产品」。编号 D 开头的行动卡是演示数据，引用时说明。"
        )


LINES = {}
for _spec in (_json(ROOT / "lines.json") or {}).get("lines", []):
    try:
        LINES[_spec["id"]] = Line(_spec)
    except Exception as _e:  # 一条品线口径坏了不拖垮另一条
        sys.stderr.write(f"⚠ 品线 {_spec.get('id')} 没加载：{_e}\n")
DEFAULT = next(iter(LINES), None)


def has_bot(profile):
    """这个 Agent 有没有自己的飞书应用（只看有没有填，不读出来）。没有就不能发群：不借别的机器人的身份。"""
    env = _text(pathlib.Path.home() / ".hermes" / "profiles" / profile / ".env") or ""
    got = {ln.split("=", 1)[0] for ln in env.splitlines() if "=" in ln and ln.split("=", 1)[1].strip()}
    return {"FEISHU_APP_ID", "FEISHU_APP_SECRET"} <= got


def api_key(profile):
    env = pathlib.Path.home() / ".hermes" / "profiles" / profile / ".env"
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.startswith("API_SERVER_KEY="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError(f"{env} 里没有 API_SERVER_KEY（按 ai-hub 接线：aihub apply hermes）")


_WEBFONT = re.compile(r'<link[^>]+fonts\.(?:googleapis|gstatic)\.com[^>]*>\n?')


def render_page(line, data=None, page=None, skin=True):
    """把数据注入页面的 /*VOC_DATA*/{}/*/VOC_DATA*/ 位置；导出离线版也走这里。
    原结构的页面默认套新版视觉（skin.css 内联在原样式后面，离线版也带着）；skin=False 是原来的样子。"""
    html = (page or PAGE).read_text(encoding="utf-8")
    if "<meta charset" not in html[:500]:
        html = '<meta charset="utf-8">\n' + html
    if skin and (page or PAGE) == PAGE and SKIN.exists():
        html = _WEBFONT.sub("", html)                                  # 新视觉只用本机字体，不去外网拉字体
        html = html.replace("</style>", "</style>\n<style id=\"skin\">\n" + SKIN.read_text(encoding="utf-8") + "</style>", 1)
    blob = json.dumps(data if data is not None else line.page_data(), ensure_ascii=False).replace("</", "<\\/")
    marker = "/*VOC_DATA*/{}/*/VOC_DATA*/"
    if marker not in html:
        raise RuntimeError("页面里没有 /*VOC_DATA*/ 标记")
    return html.replace(marker, blob, 1)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[workbench] " + fmt % args + "\n")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _j(self, obj, code=200):
        return self._send(code, json.dumps(obj, ensure_ascii=False))

    def _file(self, path, what):
        if path.exists():
            return self._send(200, path.read_text(encoding="utf-8"))
        return self._j({"missing": f"没有 {what}：{path}"})   # 页面按「没数据」处理，不在控制台报 404

    def _media(self, f, ctype):
        """发本机的视频 / 封面。视频要支持 Range，不然浏览器拖不了进度条。"""
        size = f.stat().st_size
        rng = self.headers.get("Range") or ""
        start, end = 0, size - 1
        if rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            try:
                start = int(a) if a else max(0, size - int(b))
                end = min(int(b), size - 1) if (a and b) else size - 1
            except ValueError:
                start, end = 0, size - 1
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        try:
            with f.open("rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _line(self, q):
        return LINES.get((q.get("line") or [""])[0]) or LINES[DEFAULT]

    def do_GET(self):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        L = self._line(q)
        if path in ("/", "/index.html", "/classic"):                   # 原来的页面结构 + 新版视觉；?skin=old 看原来的样子
            return self._send(200, render_page(L, skin=q.get("skin") != ["old"]), "text/html; charset=utf-8")
        if path == "/app":                                             # 五个页面的那一版（今天 / 声音 / 行动 / 内容 / 评测），只有带闭环数据的品线有
            if not (APP.exists() and (L.data / "loop.json").exists()):
                return self._send(404, "这条品线没有闭环数据，五个页面的那一版打不开；请回首页 /", "text/plain; charset=utf-8")
            return self._send(200, render_page(L, page=APP), "text/html; charset=utf-8")
        if path in ("/app.css", "/app.js", "/app2.js"):
            return self._send(200, (HERE / path[1:]).read_bytes(), "text/css; charset=utf-8" if path.endswith(".css") else "application/javascript; charset=utf-8")
        if path == "/api/loop":
            return self._j(L.loop() or {"error": "这条品线还没有闭环数据（先跑 voc2 calc）"})
        if path == "/api/eval":
            sets = _json(L.data / "_eval" / "sets.json")
            if not sets:
                return self._j({"error": "还没有评测集（先跑 voc2 eval <品线>）"})
            task = (q.get("task") or [""])[0]
            return self._j({"scores": L.eval_scores(), "builtAt": sets.get("builtAt"), "task": task, "set": (sets.get("tasks") or {}).get(task) if task else None})
        if path == "/api/page":
            return self._j(L.page_data())
        if path == "/api/health":
            try:
                with urllib.request.urlopen(HERMES + "/v1/health", timeout=3) as r:
                    ok = r.status == 200
            except Exception:
                ok = False
            return self._j({"workbench": True, "hermes": ok, "profile": L.profile, "own": L.own, "line": L.id, "lines": list(LINES), "config": L.cfg.get("_path")})
        if path == "/api/config":
            return self._j(L.page_config())
        if path == "/api/product":
            return self._j(L.summary((q.get("asin") or [""])[0].upper()))
        if path == "/api/products":
            return self._j({"products": [s for s in (L.summary(a) for a in L.analyzed()) if s.get("exists")]})
        if path == "/api/detail":
            asin = (q.get("asin") or [""])[0].upper()
            if not asin.isalnum():
                return self._j({"error": "asin?"}, 400)
            try:
                return self._j(L.detail.build(asin, _json(L.data / "actions.json"), L.own))
            except Exception as e:
                return self._j({"error": f"算不出 {asin} 的详情：{e}"}, 500)
        if path == "/api/status":
            return self._j(L.status())
        if path == "/api/timeline":
            return self._j(_json(L.data / "timeline.json") or {"error": "这条品线还没有时间线", "events": [], "features": []})
        if path == "/api/dashboard":
            return self._file(L.data / L.own / "dashboard.json", "看板（先跑 dashboard.py）")
        if path == "/api/alexa":
            return self._file(L.data / L.own / "alexa_compare.json", "Alexa 对比数据")
        if path == "/api/actions":
            return self._file(L.data / "actions.json", "行动项镜像")
        if path == "/api/content":
            return self._file(L.data / "content.json", "内容侧数据（先跑 fm_content.py）")
        if path == "/api/offsite":
            d = _json(L.data / L.own / "data.json") or {}
            if d.get("offsite"):
                return self._j(d["offsite"])
            return self._j({"error": "没有站外数据"}, 404)
        if path.startswith("/video/") or path.startswith("/cover/"):
            vid = path.split("/")[2].split(".")[0]
            if vid.isalnum():
                ext = ".mp4" if path.startswith("/video/") else ".jpg"
                for ln in [L] + [x for x in LINES.values() if x is not L]:
                    f = ln.data / "_content" / "videos" / (vid + ext)
                    if f.exists():
                        return self._media(f, "video/mp4" if ext == ".mp4" else "image/jpeg")
            return self._j({"error": "这条视频没拉到本机"}, 404)
        if path.startswith("/report/") or path.startswith("/img/"):
            kind, asin = path.split("/")[1], path.split("/")[2].upper()
            if asin.isalnum():
                for ln in [L] + [x for x in LINES.values() if x is not L]:      # 编号不重复，哪条品线有就给哪条的
                    if kind == "report":
                        f = ln.data / asin / "报告.html"
                        if f.exists():
                            return self._send(200, f.read_text(encoding="utf-8"), "text/html; charset=utf-8")
                    else:
                        f = ln.image(asin)
                        if f:
                            return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "image/jpeg")
        self._j({"error": "not found"}, 404)

    def _post_to_group(self, L):
        n = int(self.headers.get("Content-Length", "0"))
        req = json.loads(self.rfile.read(n) or b"{}")
        text = (req.get("text") or "").strip()
        if not L.group_id:
            return self._j({"error": "这套工作台没有配置群（只读本地数据，不发消息）。要发群，在这条品线的 voc.config.json 填 feishu.group_chat_id"}, 400)
        if not has_bot(L.profile):
            return self._j({"error": "VOC Agent 的飞书机器人还没建，发不了群。在终端跑 工作台/voc2 bot 扫码建"}, 400)
        if req.get("confirm") is not True:
            return self._j({"error": "需要在面板里点按钮确认后才能发"}, 400)
        if not text or len(text) > 4000:
            return self._j({"error": "消息为空或超过 4000 字"}, 400)
        key = (L.id, hashlib.sha1(text.encode()).hexdigest())
        if LAST_SENT.get("key") == key and time.monotonic() - LAST_SENT["at"] < 600:
            return self._j({"error": "这段话刚发过，10 分钟内不重复发"}, 400)
        if "MEDIA:" in text:                                             # Hermes 会把 MEDIA:<路径> 当成附件发出去；群消息只发文字
            return self._j({"error": "草稿里有 MEDIA: 这种附件写法，去掉再发"}, 400)
        # 用这个 Agent 自己的机器人发。不走 lark-cli：它在 Hermes 环境里绑的是原版 VOC Agent 的身份
        r = subprocess.run([HERMES_BIN, "-p", L.profile, "send", "--to", f"feishu:{L.group_id}", "--file", "-", "--json"],
                           input=text, capture_output=True, text=True, timeout=90)
        try:
            out = json.loads((r.stdout or "{}")[(r.stdout or "{}").index("{"):])
        except ValueError:
            out = {}
        ok = r.returncode == 0 and not out.get("error")
        msg_id = out.get("message_id") if ok else None
        if ok:
            LAST_SENT.update(key=key, at=time.monotonic())
        with SENT_LOG.open("a", encoding="utf-8") as f:
            f.write(f'{datetime.datetime.now():%Y-%m-%d %H:%M:%S}\t{"ok" if ok else "fail"}\t{L.group_name}\t{len(text)} 字\t{msg_id or str(out.get("error") or r.stderr[-200:]).strip()}\n')
        if not ok:
            return self._j({"error": str(out.get("error") or r.stderr[-300:] or "发送失败")}, 502)
        return self._j({"ok": True, "group": L.group_name, "message_id": msg_id, "at": f"{datetime.datetime.now():%H:%M}"})

    def _write(self, L, path, req):
        """人在页面上做的决定都从这里落盘：<数据目录>/loop_state.json 和 _eval/sets.json。只写这条品线自己的数据目录。"""
        if path == "/api/eval":
            ok, msg = evalset.set_human(L.root, req.get("task"), req.get("id"), req.get("human"))
            return self._j({"ok": ok, "msg": msg, "scores": L.eval_scores()}, 200 if ok else 400)
        if path == "/api/loop/recalc":
            ok, last = L.recalc_loop()
            return self._j({"ok": ok, "msg": last[0], "loop": L.loop()}, 200 if ok else 500)
        if path == "/api/loop/feishu":                                   # 行动卡和飞书表同步：先读你填的，再更新脚本那几列
            try:
                r = loop_feishu.sync(L.root, L.cfg)
            except loop_feishu.FeishuError as e:
                return self._j({"error": str(e)}, 502)
            return self._j({"ok": True, "msg": loop_feishu.say(r), "sync": r, "loop": L.loop()})
        if path == "/api/loop/topic":
            state = loopstate.load(L.data)
            cid, msg = loopstate.add_topic(state, req)
            if not cid:
                return self._j({"error": msg}, 400)
            loopstate.save(L.data, state)
            ok, last = L.recalc_loop()                                  # 新卡的参考视频、起草在重算里补
            return self._j({"ok": ok, "id": cid, "msg": msg if ok else "卡记下了，但重算没成：" + last[0], "loop": L.loop()})
        card = L.card(req.get("id"))
        if not card:
            return self._j({"error": "没有这张卡"}, 404)
        state = loopstate.load(L.data)
        if path == "/api/loop/op":
            ok, msg = loopstate.op(state, card, req.get("op"), req.get("fields") or {}, who=req.get("who") or "人")
            if not ok:
                return self._j({"error": msg}, 400)
            loopstate.save(L.data, state)
            return self._j({"ok": True, "msg": msg, "loop": L.loop()})
        if path == "/api/loop/fast":
            if card.get("demo"):
                return self._j({"error": "演示卡的数字是造的，不读回"}, 400)
            if not card.get("videoIds"):
                return self._j({"error": "这张卡没填发出去的视频，读不回快圈"}, 400)
            if req.get("confirm") is not True:
                return self._j({"error": "读回要调 TikHub（约 0.001 美元一条），要在页面上点确认"}, 400)
            import tk_stats
            try:
                stats = tk_stats.read(card["videoIds"])
            except tk_stats.NoClient as e:
                return self._j({"error": str(e)}, 503)
            V = {**loopstate.DEFAULT_VERIFY, **((L.cfg.get("loop") or {}).get("verify") or {})}
            loopstate.set_fast(state, card, loopstate.fast_verdict(stats, L.fast_baseline(), V))
            loopstate.save(L.data, state)
            return self._j({"ok": True, "msg": "读回来了", "loop": L.loop(), "spend": L.spend()})
        return self._j({"error": "not found"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        L = self._line(parse_qs(u.query))
        if u.path == "/api/post-to-group":
            return self._post_to_group(L)
        if u.path.startswith("/api/loop/") or u.path == "/api/eval":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._j({"error": "请求不是 JSON"}, 400)
            try:
                with WRITE_LOCK:
                    return self._write(L, u.path, req)
            except Exception as e:
                return self._j({"error": f"没做成：{e}"}, 500)
        if u.path != "/api/agent":
            return self._j({"error": "not found"}, 404)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(n) or b"{}")
            history = [m for m in req.get("messages", []) if m.get("role") in ("user", "assistant")][-12:]
            ctx = (req.get("context") or "").strip()
            system = L.system() + (f"\n用户当前在工作台看的是：{ctx}" if ctx else "")
            body = json.dumps({"model": L.profile, "stream": True,
                               "messages": [{"role": "system", "content": system}] + history}).encode()
            up = urllib.request.Request(
                f"{HERMES}/p/{L.profile}/v1/chat/completions", data=body, method="POST",
                headers={"Authorization": f"Bearer {api_key(L.profile)}", "Content-Type": "application/json"})
            resp = urllib.request.urlopen(up, timeout=600)
        except urllib.error.HTTPError as e:
            return self._j({"error": f"Hermes 返回 {e.code}"}, 502)
        except Exception as e:  # Hermes 没开、密钥没接上等
            return self._j({"error": f"连不上 Hermes：{e}"}, 503)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            while True:
                chunk = resp.readline()
                if not chunk:
                    break
                self.wfile.write(chunk)
                if chunk in (b"\n", b"\r\n"):
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            resp.close()


if __name__ == "__main__":
    if not PAGE.exists():
        sys.exit("找不到页面：工作台/index.html")
    if not LINES:
        sys.exit("lines.json 里没有能加载的品线")
    # Only the exported student edition ships this component.
    if (HERE / "voc_update.py").is_file() and (ROOT / "voc-release.json").is_file():
        sys.path.insert(0, str(HERE))
        import voc_update
        try:
            voc_update.serve(ROOT, Handler, PORT)
        except voc_update.Stop as exc:
            sys.exit(str(exc))
        sys.exit(0)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"VOC 工作台（亚马逊 + TikTok）：http://127.0.0.1:{PORT}   品线：{'、'.join(l.name for l in LINES.values())}  （Ctrl+C 停止）")
    srv.serve_forever()
