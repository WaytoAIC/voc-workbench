"""每周运转（TikTok 闭环版）：巡检行动卡、对比上次、出周报草稿、留痕。不拉数据、不花钱。

用法：python3 现场分析/weekly_loop.py <品线目录>
通常由 voc2 weekly <品线> 调用：先重算（pipeline.py，不花取数的钱），再跑这里。要先拉新评论，用 voc2 weekly <品线> --pull（会先报花费、等确认）。

做四件事：
  1. 巡检行动卡：卡住的（四种，口径 loop.verify.stuck）、到期要看的、等决定的
  2. 和上次运转比：每个声音的占比变了多少（变化不到 1 个百分点的不提）
  3. 评论区里被反复问、还没起卡的问题；模型归类评测的进度和得分
  4. 写 <数据目录>/weekly_draft.md（给人看的周报草稿），往 <数据目录>/runs.jsonl 追加一行（留痕；下次对比用）
所有数字都从 loop.json / loop_state.json / 评测集里取，这里不重新算占比，也不调模型。
"""
import datetime as dt
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import evalset  # noqa: E402
import loopstate  # noqa: E402


def jload(p, default=None):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def last_run(runs_path):
    last = None
    if runs_path.exists():
        for line in runs_path.read_text(encoding="utf-8").splitlines():
            try:
                j = json.loads(line)
            except json.JSONDecodeError:
                continue
            if j.get("kind") == "weekly":
                last = j
    return last


def build(line):
    line = pathlib.Path(line)
    line = line if line.is_absolute() else (ROOT / line).resolve()
    data = line / "数据"
    cfg = json.loads((line / "voc.config.json").read_text(encoding="utf-8"))
    raw = jload(data / "loop.json")
    if not raw:
        raise SystemExit("这条品线没有 loop.json：先跑 voc2 calc <品线>")
    own = ((cfg.get("own") or {}).get("asin") or "").upper()
    loop = loopstate.apply(raw, loopstate.load(data), cfg, data, own)
    cards = [c for c in loop["cards"] if not c.get("demo")]
    prev = last_run(data / "runs.jsonl")
    today = dt.date.today().isoformat()
    shares = {r["tag"]: r["share"] for r in loop["rows"]}
    changes = []
    if prev and prev.get("shares"):
        for tag, now in shares.items():
            was = prev["shares"].get(tag)
            if was is not None and abs(now - was) >= 1:
                changes.append({"tag": tag, "was": was, "now": now, "delta": round(now - was, 1)})
        changes.sort(key=lambda c: -abs(c["delta"]))
    due = [{"id": c["id"], "title": c["title"], **c["due"]} for c in cards if c.get("due")]
    waiting = [{"id": c["id"], "title": c["title"], "action": c["action"]} for c in cards if c.get("status", "待决定") == "待决定"]
    topics = [t for t in (loop.get("topics") or []) if not t.get("made") and t.get("n", 0) >= 2]
    scores = evalset.score(line) if (data / "_eval" / "sets.json").exists() else []
    run = {"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "kind": "weekly", "line": line.name, "dataAsOf": loop.get("asOf"),
           "byStatus": loop.get("byStatus"), "stuck": loop.get("stuck") or [], "due": due, "waiting": len(waiting), "topics": [t["topic"] for t in topics],
           "changes": changes[:8], "shares": shares,
           "eval": [{"key": s["key"], "reviewed": s["reviewed"], "total": s["total"], "pass": s.get("pass")} for s in scores]}
    L = [f"# {line.name} · 每周运转 {today}", "", f"数据截至 {loop.get('asOf')}。这份草稿由脚本生成，数字都来自工作台算好的结果；结论和取舍由人来定。", ""]
    L += ["## 先看这几件", ""]
    if run["stuck"]:
        L += [f"- **{s['id']} 卡住了**：{'；'.join(s['why'])}（{s['title']}）" for s in run["stuck"]]
    late = [d for d in due if d.get("late")]
    L += [f"- **{d['id']} {d['what']}已到期**（{d['date']}）：{d['title']}" for d in late if not any(s["id"] == d["id"] for s in run["stuck"])]
    L += [f"- {d['id']} {d['what']}：{d['date']}　{d['title']}" for d in due if not d.get("late")]
    if waiting:
        L.append(f"- {len(waiting)} 张行动卡等决定：" + "、".join(f"{w['id']}（{w['action']}）" for w in waiting))
    if not (run["stuck"] or due or waiting):
        L.append("- 没有卡住、到期或等决定的行动卡。")
    L += ["", "## 声音和上次比", ""]
    if not prev:
        L.append("- 这是第一次运转，没有可比的上一次。下次起会列出占比变化超过 1 个百分点的声音。")
    elif not changes:
        L.append(f"- 和 {prev['at']} 那次比，没有哪个声音的占比变化超过 1 个百分点。" + ("（两次用的是同一批数据）" if prev.get("dataAsOf") == loop.get("asOf") else ""))
    else:
        L += [f"- {c['tag']}：{c['was']}% → {c['now']}%（{'+' if c['delta'] > 0 else ''}{c['delta']}）" for c in changes[:8]]
    L += ["", "## 评论区里还没人回答的问题", ""]
    L += [f"- {t['topic']}：被问 {t['n']} 次，{t['kind']}" for t in topics] or ["- 没有被反复问、又还没起卡的问题。"]
    L += ["", "## 模型归类的评测", ""]
    for s in scores:
        ln = s.get("line") or {}
        res = "还没人复核" if not s["reviewed"] else (f"重合度 {s['jaccard']}" if s["multi"] else f"一致率 {s['agreePct']}%")
        verdict = ("过线" if s["pass"] else "**没过线**") if "pass" in s else f"复核满 {s['min']} 条才下结论"
        L.append(f"- {s['name']}：复核 {s['reviewed']}/{s['total']}，{res}，验收线 {ln.get('jaccard', str(ln.get('agree_pct', '—')) + '%')}，{verdict}")
    if not scores:
        L.append("- 还没有评测集：voc2 eval <品线>")
    (data / "weekly_draft.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    with (data / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(run, ensure_ascii=False) + "\n")
    return run, "\n".join(L)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    run, text = build(sys.argv[1])
    print(text)
    print(f"\n已写 weekly_draft.md，runs.jsonl 追加 1 行（卡住 {len(run['stuck'])}，到期 {len(run['due'])}，等决定 {run['waiting']}）")
