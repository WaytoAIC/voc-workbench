"""行动卡的状态：人的决定存在哪、卡怎么往前走、什么算卡住、慢圈怎么读回。

loop.py 每次重算只出「该有哪些卡、依据是什么」；人对卡做的决定（采不采纳、谁来拍、哪天发、是哪条视频、复盘结论）存在
<数据目录>/loop_state.json，重算不会冲掉。页面和 Agent 看到的是两者叠在一起的结果（apply）。

状态只有四个，顺序固定：待决定 → 执行中 → 等验证 → 已复盘。
  decide   采纳（选做法：自己拍 / 交给达人 / 接视频复刻，填负责人和计划发出日）→ 执行中；不做（写理由）→ 已复盘
  publish  填发出日期和视频（链接或 ID）→ 等验证
  review   填判断（有效 / 无效 / 看不出来）和一句复盘；无效要写下一步 → 已复盘
  reopen   回到待决定（留痕）
  amend    不换状态，只改已经填过的：执行中改做法 / 负责人 / 计划日，等验证补视频，已复盘改复盘文字（飞书表里改格子走这里）
规则在口径 loop.verify：快圈几天后看、慢圈几周后看、样本下限、四种卡住。
慢圈读回是真算的：拿对标品商品卡评论里这个声音的占比，比发出前和发出后；发出后的评论不到样本下限就只说「看不出来」。
带 demo 标记的卡（造的演示数据）不读回、不巡检。
"""
import datetime as dt
import json
import pathlib

FILE = "loop_state.json"
STATUSES = ["待决定", "执行中", "等验证", "已复盘"]
WAYS = ["自己拍", "交给达人", "接视频复刻"]
JUDGE = ["有效", "无效", "看不出来"]
DEFAULT_VERIFY = {"fast_days": 7, "slow_weeks": 4, "min_new_reviews": 20, "min_comments": 20, "effective_drop": 0.3,
                  "stuck": {"adopted_not_published": "采纳了，过了计划发出日还没发", "published_no_fast": "发出去超过快圈天数，还没看快圈",
                            "overdue_no_review": "过了慢圈时间还没复盘", "invalid_no_next": "判了无效，没写下一步"}}


def path(data_dir):
    return pathlib.Path(data_dir) / FILE


def load(data_dir):
    try:
        s = json.loads(path(data_dir).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        s = {}
    s.setdefault("ids", {})
    s.setdefault("cards", {})
    s.setdefault("custom", [])
    return s


def save(data_dir, state):
    path(data_dir).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def card_id(state, key):
    """一个声音一张卡，编号一旦给了就不变（重算时行的顺序会变，编号不能跟着跳）。"""
    if key not in state["ids"]:
        n = max([int(v.split("-")[1]) for v in state["ids"].values() if v.startswith("C-")] + [0]) + 1
        state["ids"][key] = f"C-{n:02d}"
    return state["ids"][key]


def _d(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def video_id(s):
    """从 TikTok 链接或直接给的数字里取视频 ID。"""
    import re
    m = re.search(r"/video/(\d{15,22})", str(s)) or re.fullmatch(r"\s*(\d{15,22})\s*", str(s))
    return m.group(1) if m else None


def op(state, card, name, f, who="人"):
    """对一张卡做一步。card = 叠加后的卡（要用它的当前状态和快照）。返回 (ok, 说明)。"""
    cid = card["id"]
    if card.get("demo"):
        return False, "这是演示卡，不能改"
    st = state["cards"].setdefault(cid, {"status": "待决定", "history": []})
    cur = st.get("status", "待决定")
    today = dt.date.today().isoformat()
    f = f or {}
    if name == "decide":
        if cur != "待决定":
            return False, f"这张卡已经是「{cur}」，要重新决定先点「重新打开」"
        if f.get("decision") == "不做":
            if not (f.get("note") or "").strip():
                return False, "不做要写一句理由"
            st.update({"status": "已复盘", "decision": "不做", "judgement": None, "review": f["note"].strip(), "decidedAt": today})
            msg = f"不做：{f['note'].strip()}"
        else:
            if f.get("way") not in WAYS:
                return False, "选一种做法：" + " / ".join(WAYS)
            st.update({"status": "执行中", "decision": "采纳", "way": f["way"], "owner": (f.get("owner") or "").strip(), "planDate": str(f.get("planDate") or "")[:10], "decidedAt": today})
            msg = f"采纳，{f['way']}" + (f"，{st['owner']}负责" if st["owner"] else "") + (f"，计划 {st['planDate']} 发出" if st["planDate"] else "")
        st["snapshot"] = {k: card.get(k) for k in ("tag", "action", "kind", "title", "why", "brief", "refs", "do", "verify", "voice", "draft", "questions")}
    elif name == "publish":
        if cur != "执行中":
            return False, f"只有「执行中」的卡能标发出（现在是「{cur}」）"
        when = _d(f.get("publishedAt") or today)
        if not when or when > dt.date.today():
            return False, "发出日期不对"
        vids = [v for v in (video_id(x) for x in (f.get("videos") or [])) if v]
        st.update({"status": "等验证", "publishedAt": when.isoformat(), "videoIds": vids})
        msg = f"{when.isoformat()} 发出" + (f"，视频 {len(vids)} 条" if vids else "，没填视频（快圈读不回）")
    elif name == "review":
        if cur != "等验证":
            return False, f"只有「等验证」的卡能复盘（现在是「{cur}」）"
        if f.get("judgement") not in JUDGE:
            return False, "选一个判断：" + " / ".join(JUDGE)
        if f["judgement"] == "无效" and not (f.get("next") or "").strip():
            return False, "判无效要写下一步打算怎么办"
        st.update({"status": "已复盘", "judgement": f["judgement"], "review": (f.get("review") or "").strip(), "next": (f.get("next") or "").strip(), "reviewedAt": today})
        msg = f"复盘：{f['judgement']}" + (f"。{st['review']}" if st["review"] else "")
    elif name == "reopen":
        if cur == "待决定":
            return False, "这张卡本来就在待决定"
        past = {k: st.pop(k) for k in ("decision", "publishedAt", "videoIds", "fast", "judgement", "review", "next", "reviewedAt") if k in st}
        if past:                                                # 上一轮的结果归档，不带进这一轮（不然表和页面上会看到旧的发出日期、旧结论）
            st.setdefault("past", []).append(past)
        st["status"] = "待决定"
        msg = "重新打开"
    elif name == "amend":
        can = {"执行中": {"way": "做法", "owner": "负责人", "planDate": "计划发出日"}, "等验证": {"videos": "视频"}, "已复盘": {"review": "复盘", "next": "下一步"}}.get(cur, {})
        ch = []
        for k, zh in can.items():
            if k not in f:
                continue
            key = "videoIds" if k == "videos" else k
            v = [x for x in (video_id(i) for i in (f[k] or [])) if x] if k == "videos" else str(f[k] or "").strip()
            if not v or v == st.get(key) or (k == "way" and v not in WAYS):              # 空的不当成「改成空」
                continue
            st[key] = v
            ch.append(f"{zh}改成 " + (f"{len(v)} 条" if k == "videos" else v))
        if not ch:
            return False, "没有要改的"
        msg = "；".join(ch)
    elif name == "note":
        if not (f.get("note") or "").strip():
            return False, "备注是空的"
        msg = "备注：" + f["note"].strip()
    else:
        return False, f"不认识的操作 {name}"
    st.setdefault("history", []).append({"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "who": who, "what": msg})
    return True, msg


def slow_readback(card, st, own_reviews, V):
    """慢圈：这个声音在对标品商品卡评论里的占比，发出前 vs 发出后。真算，样本不够就说看不出来。"""
    pub = _d(st.get("publishedAt"))
    tag = card.get("tag")
    if not pub or not tag or tag.startswith("_"):
        return None
    lo = pub - dt.timedelta(weeks=V["slow_weeks"] * 2)
    hi = pub + dt.timedelta(weeks=V["slow_weeks"])
    rows = [(dt.date.fromtimestamp(r["t"] / 1000), tag in (r.get("tags") or [])) for r in own_reviews if r.get("t")]
    b = [h for d, h in rows if lo <= d < pub]
    a = [h for d, h in rows if pub <= d <= hi]
    sh = lambda xs: round(sum(xs) / len(xs) * 100, 1) if xs else None
    out = {"metric": (card.get("verify") or {}).get("slow", {}).get("metric") or f"评论里提「{tag}」的占比", "since": pub.isoformat(), "until": hi.isoformat(),
           "before": {"n": len(b), "hit": sum(b), "share": sh(b)}, "after": {"n": len(a), "hit": sum(a), "share": sh(a)},
           "min": V["min_new_reviews"], "due": hi.isoformat(), "isDue": dt.date.today() >= hi}
    praise = "夸" in out["metric"]
    if len(a) < V["min_new_reviews"] or sh(b) is None:
        out["suggest"], out["why"] = "看不出来", f"发出后只有 {len(a)} 条新评论，不到 {V['min_new_reviews']} 条，先不下结论"
    else:
        before, after = sh(b), sh(a)
        better = (after >= before * (1 + V["effective_drop"])) if praise else (after <= before * (1 - V["effective_drop"]))
        out["suggest"] = "有效" if better else "无效"
        out["why"] = f"发出前 {len(b)} 条里 {sum(b)} 条（{before}%），发出后 {len(a)} 条里 {sum(a)} 条（{after}%）；" + \
                     (f"{'升' if praise else '降'}了三成以上" if better else f"{'升' if praise else '降'}幅不到三成")
    return out


def fast_verdict(stats, baseline, V):
    """快圈：这几条视频现在的数字，和对标品带货视频的中位数比。只说事实和高低，不替人下「有效」的结论（那是慢圈的事）。"""
    ok = [s for s in stats if s.get("ok")]
    if not ok:
        return {"at": dt.date.today().isoformat(), "videos": stats, "say": "没读到视频的数字：" + "；".join(s.get("error", "") for s in stats)[:120]}
    plays, likes, comments = sum(s["plays"] for s in ok), sum(s["likes"] for s in ok), sum(s["comments"] for s in ok)
    out = {"at": dt.date.today().isoformat(), "videos": stats, "plays": plays, "likes": likes, "comments": comments,
           "likeRate": round(likes / plays * 100, 1) if plays else None, "baseline": baseline or {}}
    med = (baseline or {}).get("medianPlays")
    per = plays / len(ok)
    bits = [f"{len(ok)} 条视频共 {plays:,} 次播放、{likes:,} 个赞、{comments:,} 条评论"]
    if med:
        bits.append(f"单条 {per:,.0f} 次播放，对标品带货视频中位数是 {med:,}，" + ("高于中位数" if per >= med else "低于中位数"))
    if comments < V["min_comments"]:
        bits.append(f"评论只有 {comments} 条，不到 {V['min_comments']} 条，评论区的反应先不下结论")
    out["say"] = "；".join(bits)
    return out


def set_fast(state, card, fast):
    st = state["cards"].setdefault(card["id"], {"status": card.get("status", "待决定"), "history": []})
    st["fast"] = fast
    st.setdefault("history", []).append({"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "who": "工作台", "what": "读回快圈：" + fast.get("say", "")[:80]})


def add_topic(state, topic):
    """评论区的一个问题 → 起成一张「用视频回答」的卡。重复的不再起。"""
    name = (topic.get("topic") or "").strip()
    if not name:
        return None, "问题是空的"
    for cu in state["custom"]:
        if cu.get("topic") == name:
            return cu["id"], "这个问题已经有卡了"
    n = max([int(cu["id"].split("-")[1]) for cu in state["custom"]] + [0]) + 1
    ex = topic.get("ex") or {}
    cu = {"id": f"Q-{n:02d}", "topic": name, "n": topic.get("n"), "likes": topic.get("likes"), "kind": topic.get("kind", ""), "thing": topic.get("thing", ""),
          "text": ex.get("text", ""), "zh": ex.get("zh", ""), "video": ex.get("video"), "at": dt.date.today().isoformat()}
    state["custom"].append(cu)
    return cu["id"], "起好了"


def video_scope(vc):
    """旧快照只保留前四条样例。未保留来源的部分不可外推。"""
    counts = vc.get("sources") or {}
    if not counts:
        for ex in vc.get("ex") or []:
            src = ex[2] if len(ex) > 2 else ""
            counts[src] = counts.get(src, 0) + 1
    own = counts.get("对标品", 0)
    peer = counts.get("竞品", 0)
    popular = counts.get("品类爆款", 0)
    unknown = max(0, vc["n"] - own - peer - popular)
    parts = [f"本款视频 {own} 条"]
    for name, n in (("竞品视频", peer), ("品类爆款", popular), ("来源待核", unknown)):
        if n:
            parts.append(f"{name} {n} 条")
    if peer or popular or unknown:
        parts.append("外部及未核实评论仅供参考")
    return " · ".join(parts)


def apply(loop, state, cfg, data_dir=None, own=None):
    """把人的决定叠到重算出来的卡上；算到期和卡住；返回新的 loop（不改传进来的）。"""
    if not loop:
        return loop
    V = {**DEFAULT_VERIFY, **((cfg.get("loop") or {}).get("verify") or {})}
    V["stuck"] = {**DEFAULT_VERIFY["stuck"], **(V.get("stuck") or {})}
    today = dt.date.today()
    reviews = []
    if data_dir and own:
        try:
            d = json.loads((pathlib.Path(data_dir) / own / "data.json").read_text(encoding="utf-8"))
            reviews = [r for r in d.get("reviews", []) if not r.get("vine")]
        except (OSError, json.JSONDecodeError):
            pass
    out = dict(loop)
    cards, seen = [], set()
    for c in loop.get("cards") or []:
        c = dict(c)
        st = state["cards"].get(c["id"])
        seen.add(c["id"])
        if st and not c.get("demo"):
            snap = st.get("snapshot") or {}
            for k in ("title", "brief", "do"):                 # 采纳以后，卡上的做法以当时采纳的那版为准
                if snap.get(k) and st.get("status") != "待决定":
                    c[k] = snap[k]
            c.update({k: st[k] for k in ("status", "decision", "way", "owner", "planDate", "decidedAt", "publishedAt", "videoIds", "judgement", "review", "next", "reviewedAt", "fast", "past") if k in st})
            c["history"] = st.get("history", [])
        cards.append(c)
    for cid, st in state["cards"].items():                     # 人已经采纳过、但这次重算不再出的卡：照快照留着，不能让它凭空消失
        if cid in seen or not st.get("snapshot") or st.get("status") == "待决定":
            continue
        c = {"id": cid, "demo": False, "gone": True, **st["snapshot"]}
        c.update({k: st[k] for k in ("status", "decision", "way", "owner", "planDate", "decidedAt", "publishedAt", "videoIds", "judgement", "review", "next", "reviewedAt", "fast", "past") if k in st})
        c["history"] = st.get("history", [])
        cards.append(c)
    stuck_all = []
    for c in cards:
        if c.get("demo"):
            continue
        s, flags = c.get("status", "待决定"), []
        pub, plan = _d(c.get("publishedAt")), _d(c.get("planDate"))
        if s == "执行中":
            if plan:
                c["due"] = {"what": "计划发出", "date": plan.isoformat(), "late": today > plan}
                if today > plan:
                    flags.append("adopted_not_published")
            elif _d(c.get("decidedAt")) and (today - _d(c["decidedAt"])).days > V["fast_days"]:
                flags.append("adopted_not_published")
        if s == "等验证" and pub:
            fast_due = pub + dt.timedelta(days=V["fast_days"])
            c["verifyDates"] = {"fast": fast_due.isoformat(), "slow": (pub + dt.timedelta(weeks=V["slow_weeks"])).isoformat()}
            c["slowRead"] = slow_readback(c, c, reviews, V)
            if not c.get("fast") and today > fast_due + dt.timedelta(days=3) and c.get("videoIds"):
                flags.append("published_no_fast")
            if today > pub + dt.timedelta(weeks=V["slow_weeks"]):
                flags.append("overdue_no_review")
            c["due"] = {"what": "慢圈到期", "date": c["verifyDates"]["slow"], "late": today > _d(c["verifyDates"]["slow"])} if c.get("fast") or today > fast_due else \
                       {"what": "看快圈", "date": fast_due.isoformat(), "late": False}
        if s == "已复盘" and c.get("judgement") == "无效" and not (c.get("next") or "").strip():
            flags.append("invalid_no_next")
        if flags:
            c["stuck"] = [V["stuck"][f] for f in flags]
            stuck_all.append({"id": c["id"], "title": c.get("title"), "why": c["stuck"]})
    out["rows"] = [dict(r, videoScope=video_scope(r["vc"])) if r.get("vc") else r
                   for r in loop.get("rows", [])]
    scopes = {r["tag"]: r["videoScope"] for r in out["rows"] if r.get("videoScope")}
    for card in cards:
        scope = scopes.get(card.get("tag"))
        if scope and card.get("why"):
            card["why"] = [scope if w.startswith("视频评论区里") else w for w in card["why"]]
    out["cards"] = cards
    out["verifyRules"] = {k: V[k] for k in ("fast_days", "slow_weeks", "min_new_reviews", "min_comments", "effective_drop")}
    out["stuck"] = stuck_all
    out["byStatus"] = {s: sum(1 for c in cards if c.get("status", "待决定") == s) for s in STATUSES}
    return out
