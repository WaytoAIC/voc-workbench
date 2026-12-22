"""读 voc.config.json（VOC 唯一真相源），并把一份 data.json 里的标签、阶段换成统一词表。

用法（脚本里）：
    import voccfg
    cfg = voccfg.load(path)              # 从 path 往上找 voc.config.json；也认环境变量 VOC_CONFIG
    notes = voccfg.canonicalize(d, cfg)  # 原地把 d 的标签 / 阶段换成一级词；返回改了什么（给体检打印）
    voccfg.vocab(cfg)                    # (neg 集合, pos 集合, tag→阶段)
    voccfg.extras(cfg)                   # 凑合做法 / 人群 / 场景三个附加字段的词表：{"diy": [...], "who": [...], "where": [...]}
    voccfg.extra(cfg, "who", ["狗"])      # 模型写的值 → 词表里的词（认别名、去重、丢掉词表外的）
"""
import json
import os
import pathlib
import sys

NAME = "voc.config.json"
_cache = {}


def find(start=None):
    env = os.environ.get("VOC_CONFIG")
    if env and pathlib.Path(env).exists():
        return pathlib.Path(env).resolve()
    starts = [pathlib.Path(start).resolve() if start else None, pathlib.Path(__file__).resolve(), pathlib.Path.cwd()]
    for s in starts:
        if not s:
            continue
        for p in [s, *s.parents]:
            if (p / NAME).exists():
                return p / NAME
    me = pathlib.Path(__file__).resolve().parent
    for example in (me / "voc.config.example.json", me.parent / "skill" / "voc.config.example.json"):
        if example.exists():                  # 公开版：没建 voc.config.json 就先用 skill 自带的样例，并提醒
            sys.stderr.write(f"⚠ 没找到 {NAME}，先用样例 {example}；正式用请复制一份到项目根目录改成自己的\n")
            return example
    raise FileNotFoundError(f"找不到 {NAME}：放在项目根目录，或设环境变量 VOC_CONFIG")


def data_dir(start=None):
    """每个 ASIN 的分析目录（<ASIN>/data.json、报告.html、dashboard.json、timeline.json、runs.jsonl 都在这），返回绝对路径。按顺序：
      1. 环境变量 VOC_DATA_DIR；
      2. 口径文件所在的项目根：有 现场分析/ 就是它，没有就是 voc-reports/。用的是样例口径（skill/voc.config.example.json）时，项目根 = skill/ 的上一级；
      3. 只装了技能（旁边没有 workbench/）又没建 voc.config.json：当前目录的 voc-reports/，不写到技能目录旁边。
         以前的版本写在技能目录旁边；那里有产品数据、当前目录的 voc-reports/ 里还没有时，接着用旧的，并提醒怎么挪。
    所有脚本都从这里取，别各写各的默认值。"""
    env = os.environ.get("VOC_DATA_DIR")
    if env:
        return pathlib.Path(env).expanduser().resolve()
    p = find(start)
    sample = p.name == "voc.config.example.json"
    root = p.parent.parent if sample else p.parent
    if sample and not os.environ.get("VOC_CONFIG") and not (root / "workbench" / "voccfg.py").exists():
        here, old = pathlib.Path.cwd() / "voc-reports", root / "voc-reports"
        if here == old or not any(old.glob("*/data.json")):
            return here
        use = here if any(here.glob("*/data.json")) else old
        sys.stderr.write(f"⚠ 旧位置 {old} 里还有产品数据，这次用的是 {use}；想放在一起，把旧位置里的东西都挪进 {here}\n")
        return use
    local = root / "现场分析"
    return local if local.exists() else root / "voc-reports"


def load(start=None):
    p = find(start)
    if p not in _cache:
        _cache[p] = json.loads(p.read_text(encoding="utf-8"))
        _cache[p]["_path"] = str(p)
    return _cache[p]


def vocab(cfg):
    neg, pos = cfg["tags"]["neg"], cfg["tags"]["pos"]
    return set(neg), set(pos), {**neg, **pos}


def _alias(cfg, kind):
    return {k: v for k, v in cfg[kind]["alias"].items() if not k.startswith("_")}


def tag(cfg, t):
    """一个标签名 → 一级标签名（没有别名就原样返回）。"""
    return _alias(cfg, "tags").get(t, t)


def stage(cfg, s):
    return _alias(cfg, "stages").get(s, s)


EXTRA_FIELDS = ("diy", "who", "where")     # 评论上的三个附加字段：凑合做法 / 人群 / 场景
EXTRA_ZH = {"diy": "凑合做法", "who": "人群", "where": "场景"}


def _extra_block(cfg, field):
    if field == "diy":
        return cfg.get("diy") or {}
    return (cfg.get("segments") or {}).get(field) or {}


def extras(cfg):
    """三个附加字段各自的词表（按 voc.config.json 里的顺序）。口径文件是旧版、没有这几块时返回空列表。"""
    out = {}
    for f in EXTRA_FIELDS:
        lst = _extra_block(cfg, f).get("list") or []
        out[f] = [k for k in lst if not str(k).startswith("_")]
    return out


def extra(cfg, field, values, limit=2):
    """模型写的一组值 → 词表里的词：认别名、去重、丢掉词表外的，最多留 limit 个。values 不是数组就当空。"""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    blk = _extra_block(cfg, field)
    alias = {k: v for k, v in (blk.get("alias") or {}).items() if not k.startswith("_")}
    known = set(extras(cfg)[field])
    out = []
    for v in values:
        if not isinstance(v, str):
            continue
        v = v.strip(" 「」")
        v = alias.get(v, v)
        if v in known and v not in out:
            out.append(v)
    return out[:limit]


def diy_cost(cfg, name):
    return ((cfg.get("diy") or {}).get("list") or {}).get(name, "")


def _dedupe(xs):
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


def canonicalize(d, cfg):
    """原地改 d：tagsNeg / tagsPos / tagStage / stages / reviews[].tags / problems / praises / alexa.items[].tags。
    返回 notes：{"aliased": {旧: 新}, "notInVocab": [...], "stageAliased": {旧: 新}}。"""
    ta, sa = _alias(cfg, "tags"), _alias(cfg, "stages")
    neg, pos, stage_of = vocab(cfg)
    used_alias, used_stage = {}, {}

    def T(t):
        if t in ta:
            used_alias[t] = ta[t]
            return ta[t]
        return t

    def S(s):
        if s in sa:
            used_stage[s] = sa[s]
            return sa[s]
        return s

    for k in ("tagsNeg", "tagsPos"):
        if k in d:
            d[k] = _dedupe([T(t) for t in d[k]])
    for r in d.get("reviews", []):
        if r.get("tags"):
            r["tags"] = _dedupe([T(t) for t in r["tags"]])
    for grp in ("problems", "praises"):
        for item in d.get(grp, []):
            old = item.get("tag", item.get("name"))
            new = T(old)
            if new != item.get("name"):
                item["tag"] = new
            elif "tag" in item and item["tag"] == item["name"]:
                item.pop("tag")
    ts = {}
    for t, s in (d.get("tagStage") or {}).items():
        ts[T(t)] = S(s)
    # 一级词表里定了阶段的，以词表为准；评论里用到的一级标签没写阶段的，按词表补上
    used_now = {T(t) for r in d.get("reviews", []) for t in r.get("tags", [])} | set(d.get("tagsNeg", [])) | set(d.get("tagsPos", []))
    for t in list(ts) + sorted(used_now):
        if t in stage_of:
            ts[t] = stage_of[t]
    if ts or d.get("tagStage") is not None:
        d["tagStage"] = ts
    d["stages"] = list(cfg["stages"]["order"])
    for it in (d.get("alexa") or {}).get("items", []):
        if it.get("tags"):
            it["tags"] = _dedupe([T(t) for t in it["tags"]])
    known = neg | pos
    used = {t for r in d.get("reviews", []) for t in r.get("tags", [])} | set(d.get("tagsNeg", [])) | set(d.get("tagsPos", []))
    return {"aliased": used_alias, "stageAliased": used_stage, "notInVocab": sorted(used - known)}


REQUIRED_REVIEW = {"star": (int, float), "t": (int, float), "en": str}


def validate(d):
    """data.json 的最小结构检查（不依赖第三方库；完整字段说明见 现场分析/data.schema.json）。返回错误列表，空 = 通过。"""
    errs = []
    if not isinstance(d, dict):
        return ["data.json 顶层必须是对象"]
    prod = d.get("product")
    if not isinstance(prod, dict) or not prod.get("asin"):
        errs.append("缺 product.asin")
    rv = d.get("reviews")
    if not isinstance(rv, list) or not rv:
        errs.append("reviews 必须是非空数组")
        return errs
    for i, r in enumerate(rv[:5000]):
        if not isinstance(r, dict):
            errs.append(f"reviews[{i}] 不是对象")
            continue
        for k, typ in REQUIRED_REVIEW.items():
            if not isinstance(r.get(k), typ):
                errs.append(f"reviews[{i}] 缺 {k} 或类型不对")
        s = r.get("star")
        if isinstance(s, (int, float)) and not 1 <= s <= 5:
            errs.append(f"reviews[{i}].star 要在 1–5")
        if "tags" in r and not isinstance(r["tags"], list):
            errs.append(f"reviews[{i}].tags 要是数组")
        if len(errs) > 20:
            errs.append("…（错误太多，先修前面的）")
            break
    for k in ("tagsNeg", "tagsPos"):
        if k in d and not isinstance(d[k], list):
            errs.append(f"{k} 要是数组")
    for k in ("problems", "praises"):
        for j, item in enumerate(d.get(k) or []):
            if not isinstance(item, dict) or not item.get("name"):
                errs.append(f"{k}[{j}] 缺 name")
    return errs
