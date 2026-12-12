"""行动卡 ⇄ 飞书多维表格「行动卡」。

每个字段只归一方写：
  你填   决定、做法、负责人、计划发出日、发出日期、视频链接、结论、复盘或理由、下一步
  脚本写 其余所有列（依据、原话、怎么拍、起草、读数、状态、同步提示、同步时间）
一次同步 = 先读表、再写表：
  1. 读：表里你填的格子和上次同步时不一样，才往前走一步（走 loopstate 的同一套规则，和页面上点按钮一样）；
     填得不全、对不上的不硬做，在「同步提示」里写缺什么，补上以后下次同步再走。
  2. 写：把脚本那几列更新到最新；没有这张卡就新建一行。你填过的格子不动；
     在页面上做过、表里还空着的决定补进表里；在页面上退回待决定，表里的决定、发出日期、视频、结论跟着清空。
清空「决定」= 重新打开。演示卡（D 开头，数字是造的）不进表。

表在口径 feishu.loop 里配：{"base","table","url","as"}。没配就什么都不做。只写这一张表，不碰别的。
用法：python3 现场分析/loop_feishu.py <品线目录> [--dry]     --dry 只说会改什么，不写表也不写本机
"""
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import loopstate  # noqa: E402

LARK = os.environ.get("LARK_CLI") or shutil.which("lark-cli") or str(pathlib.Path.home() / ".hermes/node/bin/lark-cli")
HUMAN = ["决定", "做法", "负责人", "计划发出日", "发出日期", "视频链接", "结论", "复盘或理由", "下一步"]
SCRIPT = ["行动", "编号", "状态", "同步提示", "依据", "买家原话", "怎么拍", "起草的开头", "怎么算有效", "读数", "用什么接", "品线"]
SELECT = {"决定", "做法", "结论", "状态", "用什么接", "品线"}
DATES = {"计划发出日", "发出日期"}


class FeishuError(Exception):
    pass


def lark(args, body=None, conf=None):
    """调 lark-cli base。body 走临时文件（lark-cli 只认当前目录下的相对路径）。"""
    conf = conf or {}
    env = {k: v for k, v in os.environ.items() if k != "HERMES_HOME"}                 # 用本机登录的账号，不借别的 Agent 的身份
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [LARK, "base", *args, "--as", conf.get("as", "user"), "--base-token", conf["base"], "--table-id", conf["table"]]
        if body is not None:
            (pathlib.Path(tmp) / "body.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            cmd += ["--json", "@body.json"]
        if args[0] == "+record-list":
            cmd += ["--format", "ndjson", "--output", "rows.ndjson"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=tmp, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise FeishuError(f"连不上飞书：{type(e).__name__}")
        if args[0] == "+record-list" and r.returncode == 0:
            f = pathlib.Path(tmp) / "rows.ndjson"
            return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()] if f.exists() else []
    out = {}
    for s in (r.stdout, r.stderr):
        try:
            out = json.loads(s)
            break
        except (json.JSONDecodeError, TypeError):
            continue
    if r.returncode != 0 or not out.get("ok"):
        raise FeishuError("飞书没接受：" + str((out.get("error") or {}).get("message") or (r.stderr or r.stdout)[-200:]))
    return out.get("data") or {}


def text(v):
    """把表里读回来的格子变成一行字：选项取名字、人取名字、日期取年月日、链接取原文。"""
    if v is None:
        return ""
    if isinstance(v, list):
        return "、".join(x for x in (text(i) for i in v) if x)
    if isinstance(v, dict):
        return str(v.get("name") or v.get("text") or v.get("link") or "").strip()
    return str(v).strip()


def human(row):
    h = {k: text(row.get(k)) for k in HUMAN}
    for k in DATES:
        h[k] = h[k].replace("/", "-")[:10]
    return h


def videos(s):
    return [x for x in re.split(r"[\s,，、;；]+", re.sub(r"\[[^\]]*\]\(([^)]+)\)", r" \1 ", s or "")) if loopstate.video_id(x)]


def advance(state, card, h, seen, who="飞书表"):
    """照表里填的往前走。返回 (走了哪几步, 缺什么)。一步走不动就停，不跳步。"""
    did, st = [], lambda: state["cards"].get(card["id"], {}).get("status", "待决定")
    card = dict(card)

    def step(name, f):
        ok, msg = loopstate.op(state, card, name, f, who=who)
        if ok:
            did.append(msg)
        return ok, msg

    if not h["决定"]:
        if (seen or {}).get("决定") and st() != "待决定":
            step("reopen", {})
        elif any(h[k] for k in HUMAN if k != "负责人"):
            return did, "先填「决定」：采纳还是不做"
        return did, ""
    f = {"decision": "不做", "note": h["复盘或理由"]} if h["决定"] == "不做" else {"way": h["做法"], "owner": h["负责人"], "planDate": h["计划发出日"]}
    if h["决定"] == "不做" and not h["复盘或理由"]:
        return did, "不做要在「复盘或理由」里写一句"
    if st() != "待决定" and state["cards"][card["id"]].get("decision") != h["决定"]:     # 改主意了：留痕地重新打开，再按新的定
        if h["决定"] == "采纳" and not h["做法"]:
            return did, "采纳了要选「做法」"
        step("reopen", {})
    if st() == "待决定":
        card["status"] = "待决定"
        ok, msg = step("decide", f)
        if not ok:
            return did, "采纳了要选「做法」" if "做法" in msg else msg
    elif h["决定"] == "采纳":
        step("amend", f)
    if h["决定"] == "不做":
        return did, ""
    if st() == "执行中":
        if not h["发出日期"]:
            return did, "填了视频链接，还缺「发出日期」" if h["视频链接"] else ("还没填「发出日期」，先不看结论" if h["结论"] else "")
        ok, msg = step("publish", {"publishedAt": h["发出日期"], "videos": videos(h["视频链接"])})
        if not ok:
            return did, "「发出日期」不能晚于今天" if "日期" in msg else msg
    elif st() == "等验证":
        step("amend", {"videos": videos(h["视频链接"])})
    hint = "没认出视频链接，要 TikTok 的视频地址（带 /video/ 和一串数字）" if h["视频链接"] and not videos(h["视频链接"]) else ""
    if st() == "等验证" and h["结论"]:
        ok, msg = step("review", {"judgement": h["结论"], "review": h["复盘或理由"], "next": h["下一步"]})
        if not ok:
            return did, "判无效要填「下一步」" if "下一步" in msg else msg
    elif st() == "已复盘" and state["cards"][card["id"]].get("decision") != "不做":
        step("amend", {"review": h["复盘或理由"], "next": h["下一步"]})
    return did, hint


def readings(c):
    out = []
    if (c.get("fast") or {}).get("say"):
        out.append(f"快圈（{c['fast'].get('at', '')}）：{c['fast']['say']}")
    s = c.get("slowRead")
    if s:
        out.append(f"慢圈（到 {s.get('due', '')}）：{s.get('why', '')}。脚本的参考判断：{s.get('suggest', '')}")
    if c.get("stuck"):
        out.append("卡住：" + "；".join(c["stuck"]))
    return "\n".join(out)


def columns(c, line_name, hint=""):
    """一张卡 → 脚本写的那几列。"""
    b, v, d = c.get("brief") or {}, c.get("verify") or {}, c.get("draft") or {}
    slow = v.get("slow") or {}
    lines = lambda title, xs: [f"{title}：" + "；".join(xs)] if xs else []
    how = lines("要讲", b.get("say")) + lines("必须拍到", b.get("show")) + lines("不要", b.get("dont"))
    how += [f"商品卡同步改：{b['card']}"] if b.get("card") else []
    how += [f"产品同步查：{b['product']}"] if b.get("product") else []
    ok = lines("快圈", v.get("fast"))
    if slow.get("metric"):
        ok.append(f"慢圈（{slow.get('window', '')}）：{slow['metric']}" + (f"，现在 {slow['start']}" if slow.get("start") not in (None, "", "—") else "") + (f"，目标 {slow['target']}" if slow.get("target") else ""))
    return {"行动": c.get("title") or "", "编号": c["id"], "状态": c.get("status", "待决定"), "同步提示": hint,
            "依据": "\n".join(c.get("why") or []),
            "买家原话": "\n".join(f"{zh or en}（{src}）\n{en}" if zh and zh != en else f"{en}（{src}）" for en, zh, src in [(list(q) + ["", "", ""])[:3] for q in c.get("voice") or []]),
            "怎么拍": "\n".join(how), "起草的开头": "\n".join(d.get("hooks") or []), "怎么算有效": "\n".join(ok), "读数": readings(c),
            "用什么接": c.get("action") or "", "品线": line_name}


def decided(c):
    """这张卡在本机上的决定 → 表里该是什么样（只用来补空格子）。负责人是飞书账号，认不准就不补。"""
    out = {}
    if c.get("status", "待决定") == "待决定":
        return out
    if c.get("decision"):
        out["决定"] = c["decision"]
    for k, f in (("way", "做法"), ("planDate", "计划发出日"), ("publishedAt", "发出日期"), ("judgement", "结论"), ("review", "复盘或理由"), ("next", "下一步")):
        if c.get(k):
            out[f] = c[k]
    return out


def cell(k, v):
    if k in SELECT:
        return [v] if v else []
    if k in DATES:
        return f"{v} 00:00" if v else None
    return v or None                                                                 # 空的写 null = 清空格子


def sync(root, cfg=None, dry=False, call=lark):
    """返回 {"did": [...], "hints": [...], "created": n, "updated": n, "at": ...}。call 可换成假的（测试用）。"""
    root = pathlib.Path(root)
    data = pathlib.Path(os.environ.get("VOC_DATA_DIR") or root / "数据")
    cfg = cfg or json.loads((root / "voc.config.json").read_text(encoding="utf-8"))
    conf = (cfg.get("feishu") or {}).get("loop") or {}
    if not (conf.get("base") and conf.get("table")):
        raise FeishuError("这条品线没配飞书表（voc.config.json 的 feishu.loop）")
    raw = json.loads((data / "loop.json").read_text(encoding="utf-8"))
    own, name = (cfg.get("own") or {}).get("asin"), conf.get("line") or root.name
    state = loopstate.load(data)
    fs = state.setdefault("feishu", {})
    seen_all, hints = fs.setdefault("seen", {}), fs.setdefault("hints", {})

    rows = {}
    for r in call(["+record-list"], None, conf):
        if text(r.get("品线")) == name and text(r.get("编号")):
            rows.setdefault(text(r.get("编号")), r)

    did = []
    for c in loopstate.apply(raw, state, cfg, data, own)["cards"]:
        r = rows.get(c["id"])
        if c.get("demo") or not r:
            continue
        h = human(r)
        if h == seen_all.get(c["id"], {k: "" for k in HUMAN}):                       # 你没动过这一行：不重复走
            continue
        steps, hint = advance(state, c, h, seen_all.get(c["id"]))
        did += [f"{c['id']} {s}" for s in steps]
        hints[c["id"]] = hint
        seen_all[c["id"]] = h

    new, upd, now = [], {}, dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    for c in loopstate.apply(raw, state, cfg, data, own)["cards"]:
        if c.get("demo"):
            continue
        want, r = columns(c, name, hints.get(c["id"], "")), rows.get(c["id"])
        h = human(r) if r else {k: "" for k in HUMAN}
        fill = {k: v for k, v in decided(c).items() if not h[k]}
        if r and h["决定"] and c.get("past") and c.get("status", "待决定") == "待决定" and not hints.get(c["id"]):
            fill = {k: "" for k in ("决定", "发出日期", "视频链接", "结论") if h[k]}      # 在页面上退回了待决定：表里这几格跟着清空，不然下次一改就被当成重新采纳
        if not r:
            new.append(dict({k: cell(k, v) for k, v in {**want, **fill}.items() if v}, 同步时间=now))
        else:
            diff = {k: v for k, v in want.items() if text(r.get(k)) != v.strip()}
            diff.update(fill)
            if diff:
                upd[r["record_id"]] = dict({k: cell(k, v) for k, v in diff.items()}, 同步时间=now)
        seen_all[c["id"]] = {**h, **fill}
    if not dry:
        if did:
            loopstate.save(data, state)                                              # 决定先落本机，再写表：写表失败也不丢
        for i in range(0, len(new), 200):
            call(["+record-batch-create"], {"create_records": new[i:i + 200]}, conf)
        ids = list(upd)
        for i in range(0, len(ids), 200):
            call(["+record-batch-update"], {"update_records": {k: upd[k] for k in ids[i:i + 200]}}, conf)
        fs["at"] = now
        loopstate.save(data, state)
    return {"did": did, "hints": [f"{k} {v}" for k, v in hints.items() if v], "created": len(new), "updated": len(upd), "at": now, "url": conf.get("url", "")}


def say(r, dry=False):
    bits = [f"从表里读到 {len(r['did'])} 个新决定" if r["did"] else "表里没有新决定", f"新建 {r['created']} 行、更新 {r['updated']} 行"]
    if r["hints"]:
        bits.append(f"{len(r['hints'])} 张卡填得不全：" + "；".join(r["hints"]))
    return ("（演练，没写）" if dry else "") + "，".join(bits)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    try:
        res = sync(sys.argv[1], dry="--dry" in sys.argv)
    except FeishuError as e:
        sys.exit(str(e))
    print(say(res, "--dry" in sys.argv))
    for x in res["did"]:
        print("  ·", x)
