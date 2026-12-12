"""「改动与效果」页的示意数据：周曲线 + 每次改动的竖线 + 断货 / 大促灰带 + 每次改动的结果，写 现场分析/<自家>/changes.json。

用法：python3 现场分析/_demo/build_changes.py
这页要讲清的是「类型」：改动画成竖线、特殊周标灰不下结论、到期判成 有效 / 无效 / 还看不出来 / 进行中。
- 竖线和结果：直接读 现场分析/actions.json（飞书「行动项跟踪」镜像）里的卡——上线日、AI 判断、复盘结论都是卡上写的，卡改了这里跟着变。
- 周曲线：示意。自家真实评论约 1 条/月，按周算不出曲线，所以用一条和卡片结论对得上的示意线（基线段手写，之后每周按固定种子小幅波动往后续），
  每次运转往后延到最新完整周，页面看起来和项目一起往前走。不要拿这条线的数值下业务结论。
"""
import datetime as dt
import json
import pathlib
import random
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import voccfg  # noqa: E402

CFG = voccfg.load(HERE)
OWN = CFG["own"]["asin"].upper()
TODAY = dt.date.today()
START = dt.date(2026, 8, 10)                                      # 周一
BASE = [21.5, 22.8, 21.0, 20.2, 19.6, 17.9, 17.1, 16.4, 18.8, 18.1, 17.6, 17.9, 17.4]   # 8/10 … 11/2
SPEC = {"metric": "差评里说「边角翘、粘不住」的比例",
        "marks": {"A-006": "加随货胶带", "A-012": "客服补寄胶带", "A-007": "印安装卡", "A-010": "页面写清片数"},
        "bands": [["2026-08-24", "断货"], ["2026-10-05", "大促"]]}
TONE = {"有效": "good", "无效": "bad", "看不出来": "warn"}
LABEL = {"有效": "有效", "无效": "无效", "看不出来": "还看不出来"}

latest_end = TODAY - dt.timedelta(days=(TODAY.weekday() + 1) % 7)
n = max(len(BASE), (latest_end - START).days // 7 + 1)
rnd = random.Random("voc-changes")
vals = list(BASE)
while len(vals) < n:
    vals.append(round(min(19.5, max(15.5, vals[-1] + rnd.uniform(-0.7, 0.6))), 1))
weeks = [START + dt.timedelta(days=7 * i) for i in range(n)]
show = max(0, n - 14)                                             # 最多显示最近 14 周
pos = lambda d: round((dt.date.fromisoformat(d) - weeks[show]).days / 7, 2)

acts = (json.loads((HERE / "actions.json").read_text(encoding="utf-8")) if (HERE / "actions.json").exists() else {}).get("actions", [])
by = {a["id"]: a for a in acts}
marks = []
for aid, label in SPEC["marks"].items():
    a = by.get(aid)
    if not a or not a.get("doneDate") or pos(a["doneDate"]) < 0:
        continue
    marks.append({"w": pos(a["doneDate"]), "t": label, "r": TONE.get(a.get("judgement"), "plain"), "act": aid, "date": a["doneDate"][5:]})
marks.sort(key=lambda m: m["w"])
results = []
for a in acts:
    if a.get("judgement"):
        results.append({"chip": [TONE[a["judgement"]], LABEL[a["judgement"]]], "title": a.get("problem") or a["id"], "text": a.get("review") or a.get("actual") or "", "act": a["id"]})
for a in acts:
    if not a.get("judgement") and a.get("status") in ("执行中", "等验证"):
        when = (f"{a['doneDate'][5:]} 上线" if a.get("doneDate") else (f"计划 {a['planDate'][5:]} 完成" if a.get("planDate") else "执行中")) + (f"，{a['verifyDate'][5:]} 看结果" if a.get("verifyDate") else "")
        results.append({"chip": ["plain", "进行中" if a["status"] == "执行中" else "等验证"], "title": a.get("problem") or a["id"], "text": when, "act": a["id"]})
out = {"_说明": "改动与效果页的示意数据（_demo/build_changes.py 生成）：竖线和结果来自 actions.json 的行动卡，周曲线是示意，不拿数值下结论。",
       "asOf": latest_end.isoformat(), "metric": SPEC["metric"],
       "weeks": [f"{w.month}/{w.day}" for w in weeks[show:]], "values": vals[show:], "marks": marks,
       "bands": [{"w": pos(d), "t": t} for d, t in SPEC["bands"] if 0 <= pos(d) <= n - show - 1], "results": results}
p = HERE / OWN / "changes.json"
p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"改动与效果：{len(out['weeks'])} 周（{out['weeks'][0]}–{out['weeks'][-1]}），{len(marks)} 条改动线，{len(results)} 条结果 → {p}")
