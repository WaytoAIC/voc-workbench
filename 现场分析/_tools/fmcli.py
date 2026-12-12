"""FastMoss CLI 的薄封装：统一调用、记账、守预算。TikTok 侧的取数脚本（fm_pull.py / fm_content.py）都走这里。

- 调用：fastmoss call --tool <名> --args <json> --output data（本机已 OAuth 登录；CLI 在 PATH 或 ~/.local/bin）
- 记账：每次调用往工作台根目录的 取数台账.jsonl 追加一行（时间、工具、参数、估算点数、返回条数、成不成功）
- 预算：台账里 FastMoss 估算点数累计超过 FM_BUDGET（默认 200）就拒绝再调，先问人。真实余额用 balance() 查（不扣点）
- 测试：FM_STUB=<目录> 时不联网，从该目录读 <工具>-<参数哈希>.json
"""
import datetime as dt
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
LEDGER = pathlib.Path(os.environ.get("VOC_LEDGER") or ROOT / "取数台账.jsonl")
BUDGET = int(os.environ.get("FM_BUDGET", "200"))
STUB = pathlib.Path(os.environ["FM_STUB"]) if os.environ.get("FM_STUB") else None
# 2026-12-10 实测：video_script_info 一次扣约 4 点，而且没有字幕（返回空列表）也照扣；评论和视频榜一次 1 点
COST = {"product_review_list": 1, "product_video_list": 1, "video_script_info": 4, "product_search": 1, "video_detail_analysis": 1,
        "product_overview": 3, "credit_usage_summary": 0}
BIN = shutil.which("fastmoss") or str(pathlib.Path.home() / ".local/bin/fastmoss")


class BudgetExceeded(RuntimeError):
    pass


def spent(source="fastmoss"):
    if not LEDGER.exists():
        return 0
    n = 0
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        try:
            j = json.loads(line)
        except json.JSONDecodeError:
            continue
        if j.get("source") == source and j.get("ok"):
            n += j.get("cost", 0)
    return n


def log(row):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": dt.datetime.now().isoformat(timespec="seconds"), **row}, ensure_ascii=False) + "\n")


def _key(tool, args):
    return f"{tool}-{hashlib.sha1(json.dumps(args, sort_keys=True).encode()).hexdigest()[:12]}"


def call(tool, args, note="", tries=3):
    """返回 (data, err)。data 是 CLI --output data 打出来的 JSON；失败时 data=None、err 是一句话。"""
    cost = COST.get(tool, 1)
    if STUB:
        p = STUB / (_key(tool, args) + ".json")
        return (json.loads(p.read_text(encoding="utf-8")), None) if p.exists() else (None, f"桩里没有 {p.name}")
    if cost and spent() + cost > BUDGET:
        raise BudgetExceeded(f"FastMoss 已用 {spent()} 点，再调 {tool} 会超过预算 {BUDGET} 点：先问人要不要加预算（FM_BUDGET）")
    err = ""
    for i in range(tries):
        r = subprocess.run([BIN, "call", "--tool", tool, "--args", json.dumps(args, ensure_ascii=False), "--output", "data"],
                           capture_output=True, text=True, timeout=120)
        out = (r.stdout or "").strip()
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            data, err = None, (out or r.stderr or "").strip()[-300:]
        if isinstance(data, list) and r.returncode == 0:      # 有的工具直接回列表（空列表 = 没数据，但照样扣点）
            data = {"items": data}
        if isinstance(data, dict) and not data.get("error") and r.returncode == 0:
            log({"source": "fastmoss", "tool": tool, "args": args, "cost": cost, "ok": True, "note": note})
            return data, None
        err = err or json.dumps(data, ensure_ascii=False)[:300]
        if any(k in err.lower() for k in ("credit", "exhaust", "unauthor", "invalid", "not found", "permission")):
            break                                             # 没额度 / 没权限 / 参数错：重试没用
        time.sleep(2 + i * 3)
    log({"source": "fastmoss", "tool": tool, "args": args, "cost": 0, "ok": False, "note": note, "error": err[:200]})
    return None, err or "调用失败"


def balance():
    data, err = call("credit_usage_summary", {})
    return ((data or {}).get("balance") or {}).get("available_credits"), err
