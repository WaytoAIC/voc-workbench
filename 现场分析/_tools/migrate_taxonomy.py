"""一次性迁移：把 现场分析/*/data.json 和 reddit/tags.json、reddit/config.json 换成 voc.config.json 的统一词表。

用法：python3 现场分析/_tools/migrate_taxonomy.py [--dry-run]
之后要重跑 analyze.py / dashboard.py / render.py / reddit 分析，数字才会按新口径更新。
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import voccfg  # noqa: E402

LIVE = HERE.parent
cfg = voccfg.load(LIVE)
dry = "--dry-run" in sys.argv
neg, pos, stage_of = voccfg.vocab(cfg)

for p in sorted(LIVE.glob("B*/data.json")):
    d = json.loads(p.read_text(encoding="utf-8"))
    before = json.dumps(d, ensure_ascii=False, sort_keys=True)
    n = voccfg.canonicalize(d, cfg)
    changed = json.dumps(d, ensure_ascii=False, sort_keys=True) != before
    print(f"{p.parent.name}: {'改了' if changed else '没变'}；别名 {len(n['aliased'])} 个"
          + (f"（{'、'.join(f'{a}→{b}' for a, b in n['aliased'].items())}）" if n["aliased"] else "")
          + (f"；阶段 {n['stageAliased']}" if n["stageAliased"] else "")
          + (f"；⚠ 词表外 {n['notInVocab']}" if n["notInVocab"] else ""))
    if changed and not dry:
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

# Reddit：tags.json 里的 neg / pos 换成一级词；config.json 去掉 taxonomy.neg/pos、stages、stage_of、onsite_map、onsite_stage（都由 voc.config.json 管）
R = LIVE / "reddit"
tp = R / "tags.json"
if tp.exists():
    tags = json.loads(tp.read_text(encoding="utf-8"))
    hits, bad = {}, set()
    for pid, t in tags.items():
        for k in ("neg", "pos"):
            new = []
            for x in t.get(k, []):
                y = voccfg.tag(cfg, x)
                if y != x:
                    hits[x] = y
                if y not in (neg if k == "neg" else pos):
                    bad.add(y)
                if y not in new:
                    new.append(y)
            t[k] = new
        for q in t.get("quotes", []):
            if q.get("topic"):
                q["topic"] = voccfg.tag(cfg, q["topic"])
    print(f"reddit/tags.json: 别名 {hits}" + (f"；⚠ 词表外 {sorted(bad)}" if bad else ""))
    if not dry:
        tp.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
cp = R / "config.json"
if cp.exists():
    c = json.loads(cp.read_text(encoding="utf-8"))
    for k in ("stages", "stage_of", "onsite_map", "onsite_stage", "demand_stage", "compare_stage", "needs", "taxonomy", "feishu"):
        c.pop(k, None)
    c["_说明"] = "站外 VOC（Reddit）采集配置：只管搜什么、去哪搜、人群和替代方案词表、每段的机会建议。标签、旅程环节、需求组、飞书 ID 都在根目录 voc.config.json。"
    c["persona"] = ["养狗", "老狗、关节不好", "养猫", "家有老人", "家有小孩", "租房", "自己滑倒过"]
    c["alt"] = ["整条楼梯地毯", "防滑胶条", "防滑漆、涂层", "狗狗防滑袜、脚垫", "楼梯门挡", "宠物坡道", "什么都不铺"]
    c["opportunities"] = {voccfg.stage(cfg, k): v for k, v in c.get("opportunities", {}).items()}
    print("reddit/config.json: 只留采集配置 + persona/alt + opportunities")
    if not dry:
        cp.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
