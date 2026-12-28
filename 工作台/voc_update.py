"""WaytoAIC VOC public client and one-time installer. Python 3.9+."""
import argparse
import contextlib
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile

VERSION = "0.4.2"
PUBLIC_KEY = "725a09b563087ab83af04fdb7814db7b722cc83af40553a38a08f51cb8ccd2fa"
REPO = "WaytoAIC/voc-workbench"
API = "https://api.github.com/repos/" + REPO + "/releases"
DOWNLOAD = "https://github.com/" + REPO + "/releases/download/"
INDEX = "voc-release.json"
PACKAGE = "voc-update.zip"
REQUIRED = {"工作台/serve.py", "工作台/index.html", "工作台/voc_update.py",
            "工作台/update-ui.js", "工作台/voc2", "现场分析/detail.py",
            "现场分析/loopstate.py", "skills/评论闭环/loopstate.py", "AGENTS.md", "CLAUDE.md"}
LIMIT = 16 * 1024 * 1024


class Stop(Exception):
    pass


def need(ok, reason):
    if not ok:
        raise Stop(reason)


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    # Text in a Windows Git checkout may use CRLF.
    return sha(data.replace(b"\r\n", b"\n"))


def version(s):
    need(isinstance(s, str) and re.fullmatch(r"(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}", s), "版本号无效")
    return tuple(map(int, s.split(".")))


def managed(name):
    if not name or len(name) > 360 or not name.isprintable() or any(c in name for c in '\\:*?"<>|'):
        return False
    for part in name.split("/"):
        if not part or part.startswith(".") or part.strip(" .") != part or part.casefold() in {
            "数据", "结果", "示例", "报告", "日志", "runs", "_log", "_raw", "_real", "_eval", "secrets", "__pycache__"
        } or re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", part, re.I):
            return False
    if name in {"README.md", "CHANGELOG.md", "AGENTS.md", "CLAUDE.md", "工作台/voc2",
                "现场分析/data.schema.json", "skills/评论闭环/口径.json"}:
        return True
    return name.startswith(("工作台/", "现场分析/", "skills/", "docs/", "agent/", "tests/")) and name.endswith(
        (".py", ".html", ".js", ".css", ".md"))


def safe(p):
    need(not p.is_symlink() and not (p.exists() and getattr(p.stat(), "st_file_attributes", 0) & 1024),
         "检测到链接或重定向目录，停止更新：" + p.name)
    return p


def component(root, name):
    need(managed(name) or name == INDEX, "禁止更新此路径：" + name)
    p = root
    for part in name.split("/"):
        p = safe(p / part)
    need(not p.exists() or (p.is_file() and p.stat().st_nlink == 1 and p.stat().st_size <= LIMIT), "无法安全替换：" + name)
    return p


def folder(p):
    safe(p).mkdir(mode=0o700, exist_ok=True)
    return p


def state(root):
    return folder(folder(root / "runs") / "voc-update")


def read(p, default=None):
    if not safe(p).is_file():
        return default
    return json.loads(p.read_bytes())


def atomic(p, data, mode=0o600):
    safe(p)
    fd, tmp = tempfile.mkstemp(prefix=".voc-", dir=p.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, p)
    finally:
        Path(tmp).unlink(missing_ok=True)


def save(p, value):
    atomic(p, encode(value))


@contextlib.contextmanager
def lock(d, name="update", wait=0):
    # Process-level lock. Closing the file also releases it after a crash.
    with safe(d / (name + ".lock")).open("a+b") as f:
        f.seek(0)
        deadline = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                need(time.monotonic() < deadline, "工作台或更新任务正在运行，请稍后再试")
                time.sleep(.15)
        yield


def validate(files):
    need(isinstance(files, dict) and 0 < len(files) <= 1500, "文件清单异常")
    seen = set()
    for name, h in files.items():
        k = unicodedata.normalize("NFC", name).casefold()
        need(managed(name) and k not in seen and re.fullmatch("[a-f0-9]{64}", h), "清单包含无效路径或摘要")
        seen.add(k)


def verify(env):
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        raise Stop("升级需要验签组件。请让 AI 用运行工作台的 Python 安装 cryptography 后再点检查更新。")
    try:
        doc = env["release"]
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC_KEY)).verify(bytes.fromhex(env["signature"]), encode(doc))
    except Exception:
        raise Stop("官方签名验证失败，未安装")
    need(doc["repo"] == REPO and doc["schema"] == 1, "发行渠道不符")
    version(doc["version"])
    validate(doc["files"])
    need(REQUIRED <= doc["files"].keys(), "缺少工作台核心组件")
    for files in doc["history"].values():
        validate(files)
    need(re.fullmatch("[a-f0-9]{64}", doc["zip_sha256"]), "安装包摘要缺失")
    return doc


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        need(u.scheme == "https" and u.hostname in {"api.github.com", "github.com",
             "release-assets.githubusercontent.com", "objects.githubusercontent.com"}, "下载跳转地址异常")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": "WaytoAIC-VOC/" + VERSION,
            "Accept": "application/octet-stream" if binary else "application/vnd.github+json"})
    cap = LIMIT if binary else 1024 * 1024
    try:
        with urllib.request.build_opener(SecureRedirect()).open(req, timeout=25 if binary else 8) as r:
            data = r.read(cap + 1)
            need(r.status == 200 and len(data) <= cap, "下载不完整")
            return data
    except (OSError, urllib.error.URLError):
        raise Stop("暂时连不上 GitHub，版本未知。原工作台可以照常用。")


def asset(v, name, meta=None):
    version(v)
    need(name in (INDEX, PACKAGE), "发行文件无效")
    try:
        return fetch(DOWNLOAD + "v" + v + "/" + name, True)
    except Stop:
        if not meta:
            meta = json.loads(fetch(API + "/tags/v" + v))
        ids = [str(a["id"]) for a in meta["assets"] if a["name"] == name]
        need(len(ids) == 1 and ids[0].isdigit(), "发布文件尚未就绪")
        return fetch(API + "/assets/" + ids[0], True)


def latest():
    try:
        raw = fetch(API + "/latest")
    except Stop:
        # GitHub's anonymous metadata API has a shared quota. Only use the
        # official stable asset, and authenticate its contents before use.
        url = "https://github.com/" + REPO + "/releases/latest/download/" + INDEX
        doc = verify(json.loads(fetch(url, True)))
        return doc["version"], None
    meta = json.loads(raw)
    tag = meta["tag_name"]
    need(not meta["draft"] and not meta["prerelease"] and tag.startswith("v"), "未找到正式版")
    version(tag[1:])
    return tag[1:], meta


def current(root):
    need(not (root / "取数台账.jsonl").exists() and not (root / "scripts/export_public.py").exists(),
         "仅支持公开版，内部工作台不接入")
    need((root / "lines.json").is_file() and (root / "工作台/serve.py").is_file(), "请选择 VOC 工作台根目录")
    info = read(component(root, INDEX))
    if not info:
        return None
    return info


def actual(root, names):
    out = {}
    for n in names:
        p = component(root, n)
        if p.is_file():
            out[n] = fingerprint(p.read_bytes())
    return out


def plan(root, env):
    doc = verify(env)
    new = doc["files"]
    info = current(root)
    if info:
        old = verify(info)
        base, previous = old["version"], old["files"]
        need(version(doc["version"]) > version(base), "没有更高的正式版本")
        disk = actual(root, set(previous) | set(new))
    else:
        history = doc["history"]
        need(history, "找不到旧版文件记录")
        disk = actual(root, set(new).union(*history.values()))
        base = max(history, key=lambda k: sum(disk.get(n) == h for n, h in history[k].items()))
        previous = history[base]
        matches = sum(disk.get(n) == h for n, h in previous.items())
        need(matches >= len(previous) * .65, "此目录和历史公开版差异过大，请先核对安装目录和自定义代码")
    changed = sorted(n for n in set(previous) | set(new) if disk.get(n) != new.get(n))
    return {"installed": base, "version": doc["version"], "notes": doc["notes"], "changed": changed,
            "removed": [n for n in changed if n not in new],
            "conflicts": [n for n in changed if disk.get(n) != previous.get(n)],
            "approval": sha(encode([str(root), base, doc, disk])), "result": "upgrade"}


def today():
    return datetime.date.today().isoformat()


def shared_file(name):
    return Path.home()/".waytoaic"/"updates-v1"/name


def enrolled(root):
    if os.name!="posix":
        return False
    path=shared_file("registry.json")
    if not path.is_file():
        return False
    data=read(path)
    return data.get("voc-workbench",{}).get("root")==str(root)


def joint(root):
    need(os.name=="posix" and Path(__file__).resolve()==root/"工作台/voc_update.py",
         "请使用原工作台内置的统一更新入口")
    need(verifier_ready(),"升级需要验签组件，请在工作台项目环境准备 cryptography")
    if __name__=="__main__":
        sys.modules.setdefault("voc_update",sys.modules[__name__])
    import wayto_pair
    return wayto_pair


def check(root, daily=False):
    if enrolled(root):
        return joint(root).preview(root,daily)
    d = state(root)
    with lock(d, wait=12):
        need(not (d / "pending.json").exists(), "上次更新中断，请运行 recover")
        info = current(root)
        base = info["release"]["version"] if info else None
        cache = d / "check.json"
        entry = read(cache, {})
        if daily and entry.get("day") == today() and entry.get("base") == base:
            if entry.get("error"):
                raise Stop(entry["error"])
            report = entry["report"]
            return dict(report, cached=True, muted=True)
        try:
            v, meta = latest()
            if base and version(v) <= version(base):
                report = {"result": "current", "installed": base, "version": base}
            else:
                env = json.loads(asset(v, INDEX, meta))
                report = plan(root, env)
                need(report["version"] == v, "发布版本不匹配")
        except Stop as exc:
            save(cache, {"day": today(), "base": base, "error": str(exc)})
            raise
        save(cache, {"day": today(), "base": base, "report": report})
        return report


def later(root, v, approval=None):
    if enrolled(root):
        return joint(root).execute(root,"later",approval)
    version(v)
    save(state(root) / "later.json", [today(), v])
    return {"result": "later"}


def payload(doc, data):
    need(sha(data) == doc["zip_sha256"] and len(data) <= LIMIT, "更新包校验未通过")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        need(len(names) == len(set(names)) and set(names) == set(doc["files"]), "安装包与清单不一致")
        need(sum(x.file_size for x in z.infolist()) <= 64 * 1024 * 1024, "安装包超出限制")
        result = {}
        for f in z.infolist():
            need(f.file_size <= LIMIT and (f.external_attr >> 16) & 0o170000 in (0, 0o100000), "无效文件类型")
            b = z.read(f)
            need(sha(b) == doc["files"][f.filename], "文件内容校验未通过")
            result[f.filename] = b
        return result


SCAN_ERROR = ("无法核实工作台或分析任务的运行状态，已停止更新。请允许官方更新器查询本机进程后重新检查。"
              "不要修改更新器、跳过检查或强行覆盖文件。")


def busy(root):
    need(not (state(root) / "busy").exists(), "还有工作在运行，请完成后再更新")
    try:
        scan_tasks(root)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Stop(SCAN_ERROR) from exc


def scan_tasks(root):
    if sys.platform == "darwin":
        rows = subprocess.check_output(["/bin/ps", "-ax", "-o", "pid=,command="], timeout=5).decode(errors="replace")
        need(any(row.split(None, 1)[0] == str(os.getpid()) for row in rows.splitlines() if row.strip()), SCAN_ERROR)
        for row in rows.splitlines():
            parts = row.split(None, 1)
            if len(parts) != 2 or not parts[0].isdigit() or int(parts[0]) == os.getpid():
                continue
            cmd = parts[1]
            if not re.search(r"(?:^|[/\\ ])(?:serve|tag|import_reviews|pipeline|weekly|weekly_loop|loop|loop_feishu|fm_pull|ss_pull)\.py(?:\s|$)", cmd):
                continue
            path = str(root)
            need(path + "/" not in cmd, "工作台或分析任务尚未退出")
            proc = subprocess.run(["/usr/sbin/lsof", "-a", "-p", parts[0], "-d", "cwd", "-Fn"],
                                  capture_output=True, timeout=6)
            cwd = [n[1:] for n in proc.stdout.decode(errors="replace").splitlines() if n.startswith("n/")]
            need(proc.returncode == 0 and len(cwd) == 1, SCAN_ERROR)
            need(not (cwd[0] == path or cwd[0].startswith(path + "/")), "工作台或分析任务尚未退出")
    elif os.name == "nt":
        script = ("Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%.exe'\" -ErrorAction Stop | "
                  "ForEach-Object { if (!$_.CommandLine) { throw 'No command line' }; $_.CommandLine }")
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, timeout=12)
        need(proc.returncode == 0 and proc.stdout.strip(), SCAN_ERROR)
        pattern = rb"(?:^|[\\/\s])(?:serve|tag|import_reviews|pipeline|weekly|weekly_loop|loop|loop_feishu|fm_pull|ss_pull)\.py(?:[\s\x22]|$)"
        need(not re.search(pattern, proc.stdout, re.I), "请先结束其他运行中的工作台和分析任务")


def probe(root):
    # This subprocess loads code only, never starts a paid fetch, posts a card or writes a review.
    test = """
import json, pathlib, runpy, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / '工作台'))
app = runpy.run_path(str(root / '工作台/serve.py'))
expected = [x['id'] for x in json.loads((root / 'lines.json').read_bytes())['lines']]
lines = app['LINES']
if not lines or set(lines) != set(expected):
    raise ValueError('line mismatch')
for k in lines:
    page = lines[k].page_data()
    if page['line']['id'] != k or any(x.get('error') for x in page['details'].values()):
        raise ValueError('broken detail')
    if not app['render_page'](lines[k], data=page):
        raise ValueError('no page')
if (root/'现场分析/loopstate.py').read_bytes() != (root/'skills/评论闭环/loopstate.py').read_bytes():
    raise ValueError('skill mismatch')
import voc_update
if voc_update.VERSION != json.loads((root / 'voc-release.json').read_bytes())['release']['version']:
    raise ValueError('version mismatch')
"""
    p = subprocess.run([sys.executable, "-I", "-B", "-c", test], cwd=root, capture_output=True, timeout=90)
    need(p.returncode == 0, "新版无法完整读取原有品线，升级验收未通过")


def filehash(p):
    return sha(p.read_bytes()) if p.is_file() else None


def journal(root, tx):
    need(isinstance(tx, str) and re.fullmatch("[a-f0-9]{24}", tx), "备份编号不正确")
    b = safe(state(root) / tx)
    meta = read(b / "backup.json")
    need(meta and meta["root"] == str(root), "备份不属于此安装")
    return b, meta


def restore(root, tx, interrupted=False):
    d = state(root)
    b, j = journal(root, tx)
    pairs = []
    for idx, item in enumerate(j["entries"]):
        name, before, mode, after = item
        p = component(root, name)
        src = safe(b / str(idx))
        need(filehash(src) == before, "备份受损，未覆盖现有文件")
        now = filehash(p)
        need(now == after or (interrupted and now == before), "更新后又修改了文件，请先处理：" + name)
        pairs.append((p, src, item))
    save(d / "pending.json", tx)
    for p, src, (name, before, mode, after) in reversed(pairs):
        now = filehash(component(root, name))
        if now == before:
            continue
        need(now == after, "恢复时检测到新改动：" + name)
        if before is None:
            p.unlink()
        else:
            atomic(p, src.read_bytes(), mode)
    save(d / "backup-id.json", j["previous"])
    (d / "check.json").unlink(missing_ok=True)
    (d / "pending.json").unlink()
    return {"result": "restored", "version": j["from"]}


def install(root, approval):
    d = state(root)
    need(not (d / "pending.json").exists(), "上次更新中断，请先恢复")
    need(approval, "请先查看变更并确认版本")
    v, meta = latest()
    env = json.loads(asset(v, INDEX, meta))
    report = plan(root, env)
    need(report["version"] == v and report["approval"] == approval, "版本或本地文件已变，请重新检查并确认")
    need(not report["conflicts"], "以下文件有自己的改动，未覆盖：" + "、".join(report["conflicts"]))
    busy(root)
    doc = env["release"]
    data = payload(doc, asset(v, PACKAGE, meta))
    data[INDEX] = encode(env)
    busy(root)
    tx = secrets.token_hex(12)
    b = d / tx
    b.mkdir(mode=0o700)
    entries = []
    for idx, n in enumerate(report["changed"] + [INDEX]):
        p = component(root, n)
        raw = p.read_bytes() if p.exists() else None
        mode = p.stat().st_mode & 0o777 if raw is not None else 0o644
        if raw is not None:
            atomic(b / str(idx), raw)
            need(filehash(b / str(idx)) == sha(raw), "未完成备份")
        entries.append([n, sha(raw) if raw is not None else None, mode, sha(data[n]) if n in data else None])
    need(plan(root, env) == report, "备份期间文件有变化，请重新检查")
    save(b / "backup.json", {"root": str(root), "entries": entries, "from": report["installed"],
                             "previous": read(d / "backup-id.json")})
    save(d / "pending.json", tx)
    try:
        for n, before, mode, after in entries:
            p = component(root, n)
            need(filehash(p) == before, "更新时发现并行修改：" + n)
            if after:
                p.parent.mkdir(parents=True, exist_ok=True)
                atomic(p, data[n], 0o755 if n == "工作台/voc2" else mode)
            else:
                p.unlink()
        need(actual(root, doc["files"]) == doc["files"], "安装后内容不符")
        probe(root)
        save(d / "backup-id.json", tx)
        save(d / "check.json", {"day": today(), "base": v,
                                "report": {"result": "current", "installed": v, "version": v}})
        (d / "pending.json").unlink()
    except BaseException:
        restore(root, tx, True)
        raise Stop("更新未通过，已恢复旧程序。请核对品线、配置和本地文件。")
    return {"result": "updated", "version": v, "backup": tx, "files": len(report["changed"])}


def failure(exc):
    if isinstance(exc, Stop):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "无法写入程序目录。请检查本机权限和正在占用文件的应用。"
    return "更新未完成，请检查安装目录、网络或恢复记录（" + type(exc).__name__ + "）"


def operation(root, action, token):
    d = state(root)
    with lock(d), lock(d, "job"):
        try:
            if enrolled(root):
                result = joint(root).execute(root,action,token)
            elif action == "apply":
                result = install(root, token)
            else:
                busy(root)
                pending = read(d / "pending.json")
                if action == "recover":
                    need(pending, "没有未完成的更新")
                    result = restore(root, pending, True)
                else:
                    need(not pending and token and token == read(d / "backup-id.json"), "请核对最近的备份编号")
                    result = restore(root, token)
            save(d / "last.json", result)
            return result
        except Exception as exc:
            save(d / "last.json", {"result": "error", "message": failure(exc)})
            raise


def verifier_ready():
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        return True
    except (ImportError, OSError):
        return False


def project_python(root):
    # Only look inside this installation. Keep an explicitly selected working Python.
    env = root / ".venv"
    if env.is_symlink() or not (env / "pyvenv.cfg").is_file() or Path(sys.prefix).resolve() == env.resolve():
        return None
    if os.environ.get("PYTHON") and verifier_ready():
        return None
    exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if exe.parent.is_symlink() or not exe.is_file() or not os.access(exe, os.X_OK):
        return None
    try:
        probe = subprocess.run([str(exe), "-I", "-B", "-c",
                                "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey"],
                               cwd=root, capture_output=True, timeout=5)
        return exe if probe.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def use_project_python(root):
    # Never launch an executable from an arbitrary --root passed to the standalone installer.
    if (Path(__file__).resolve() != root / "工作台/voc_update.py" or
            not (root / INDEX).is_file() or (root / "scripts/export_public.py").exists()):
        return
    exe = project_python(root)
    if exe and Path(sys.executable).absolute() != exe.absolute():
        os.execv(str(exe), [str(exe), "-B", *sys.argv])


def status(root):
    d = state(root)
    info = current(root)
    linked = enrolled(root)
    shared = read(shared_file("last.json"),{}) if linked else {}
    products = ({k:v["current"]["manifest"]["version"] for k,v in read(shared_file("registry.json")).items()}
                if linked else {})
    return {"products": products, "joint": linked, "verifier_ready": verifier_ready(), "project_venv": Path(sys.prefix).resolve() == (root / ".venv").resolve(),
            "version": info["release"]["version"] if info else "未接入", "backup": shared.get("backup") or read(d / "backup-id.json"),
            "pending": bool(read(d / "pending.json")) or (linked and shared_file("pending.json").exists()),
            "last": read(d / "last.json")}


def serve(root, handler, port):
    """Only the public interactive server has this wrapper. Offline exports have no updater."""
    import http.server
    use_project_python(root)
    d = state(root)
    key = secrets.token_urlsafe(32)
    session = secrets.token_hex(10)
    gate = threading.Lock()
    jobs = {"running": 0, "action": None}
    hosts = {"127.0.0.1:" + str(port), "localhost:" + str(port)}

    class Live(handler):
        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            if ctype.startswith("text/html") and self.path.split("?")[0] in {"/", "/app", "/classic", "/index.html"}:
                script = '<script defer src="/voc-update-ui.js"></script>'
                body = body.replace("</head>", script + "</head>", 1) if "</head>" in body else body + script
            super()._send(code, body, ctype)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/voc-update-ui.js":
                return self._send(200, (root / "工作台/update-ui.js").read_bytes(), "text/javascript; charset=utf-8")
            if path == "/api/update/status":
                if self.headers.get("Host") not in hosts or self.headers.get("X-VOC-Client") != "workbench":
                    return self._j({"error": "请在本地工作台操作"}, 403)
                return self._j(dict(status(root), token=key, session=session, restarting=bool(jobs["action"])))
            return super().do_GET()

        def do_POST(self):
            if self.path.startswith("/api/update/"):
                return self.update_action()
            with gate:
                if jobs["action"]:
                    return self._j({"error": "正在升级，请稍后再试"}, 409)
                jobs["running"] += 1
            try:
                return super().do_POST()
            finally:
                with gate:
                    jobs["running"] -= 1

        def update_action(self):
            try:
                host = self.headers.get("Host", "")
                need(host in hosts and self.headers.get("Origin") == "http://" + host
                     and secrets.compare_digest(self.headers.get("X-VOC-Token", ""), key)
                     and self.headers.get_content_type() == "application/json", "请从本机工作台确认升级")
                length = int(self.headers.get("Content-Length", -1))
                need(0 < length <= 1024, "请求无效")
                req = json.loads(self.rfile.read(length))
                if self.path.split("?")[0] == "/api/update/check":
                    return self._j(check(root, daily=req.get("daily") is True))
                if self.path.split("?")[0] == "/api/update/later":
                    return self._j(later(root, req["version"],req.get("approval")))
                need(self.path.split("?")[0] == "/api/update/apply", "未知动作")
                offer = (joint(root).offer() if enrolled(root) else read(d / "check.json", {}).get("report", {}))
                token = req.get("approval")
                need(token and token == offer.get("approval") and not offer.get("conflicts"), "请重新查看更新和本地改动")
                with gate:
                    need(not jobs["action"] and not jobs["running"], "正在处理任务，请稍后再试")
                    with lock(d, "job"):
                        jobs["action"] = token
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return self._j({"result": "restarting", "session": session}, 202)
            except Exception as exc:
                return self._j({"error": failure(exc)}, 409)

    with lock(d, "service"):
        need(not status(root)["pending"], "上次更新中断，请先执行 recover")
        with http.server.ThreadingHTTPServer(("127.0.0.1", port), Live) as srv:
            srv.daemon_threads = False
            save(d / "live.json", {"port": port, "session": session})
            try:
                srv.serve_forever(poll_interval=.25)
            finally:
                (d / "live.json").unlink(missing_ok=True)
        if not jobs["action"]:
            return
        try:
            operation(root, "apply", jobs["action"])
        except Exception as exc:
            save(d / "last.json", {"result": "error", "message": failure(exc)})
            if status(root)["pending"]:
                raise
    os.execv(sys.executable, [sys.executable, "-B", str(root / "工作台/serve.py"), "--port", str(port)])


def startup_port():
    value = os.environ.get("VOC2_PORT") or "8796"
    need(re.fullmatch("[1-9][0-9]{0,4}", value) and int(value) <= 65535,
         "请检查 VOC2_PORT，端口应为 1 到 65535 的整数")
    return int(value)


def running_instance(root, port):
    """Match the on-disk receipt to this listener, without redirects or credentials in output."""
    import http.client
    live = read(state(root) / "live.json", {})
    if live.get("port") != port or not live.get("session"):
        return None
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/update/status", headers={"X-VOC-Client": "workbench"})
        res = conn.getresponse()
        need(res.status == 200, "原端口正被其他服务使用，请核对端口")
        seen = json.loads(res.read(65536))
    except ConnectionRefusedError:
        return None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise Stop("无法确认原端口上的工作台身份，请检查正在运行的服务") from exc
    finally:
        conn.close()
    need(isinstance(seen, dict) and seen.get("session") == live["session"],
         "原端口与此安装的服务会话不符，未接管或结束其他服务")
    need(seen.get("version") == VERSION and not seen.get("pending") and not seen.get("restarting"),
         "工作台尚未就绪，请核对版本和恢复记录")
    return dict(port=port, version=VERSION, products=seen.get("products", {}),
                verifier_ready=seen.get("verifier_ready"), project_venv=seen.get("project_venv"))


def start_local(root):
    """Start only the installed public server. A second call must identify the same service."""
    import socket
    need(os.name == "posix" and Path(__file__).resolve() == root / "工作台/voc_update.py"
         and current(root), "请从已安装的 Mac 工作台启动")
    port = startup_port()
    d = state(root)
    with lock(d, "startup", wait=15):
        need(not status(root)["pending"], "请先恢复未完成的更新")
        existing = running_instance(root, port)
        if existing:
            return dict(result="running", **existing)
        with lock(d, "service"):
            try:
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(("127.0.0.1", port))
            except OSError as exc:
                raise Stop("指定端口不可用，未启动或关闭其他服务") from exc
        server = component(root, "工作台/serve.py")
        log = safe(root / "工作台/serve.log")
        need(not log.exists() or (log.is_file() and log.stat().st_nlink == 1), "请核对服务日志文件")
        with log.open("ab") as out:
            process = subprocess.Popen([sys.executable, "-B", str(server), "--port", str(port)],
                                       cwd=root, stdin=subprocess.DEVNULL, stdout=out,
                                       stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            need(process.poll() is None, "启动未完成，请检查工作台/serve.log")
            ready = running_instance(root, port)
            if ready:
                return dict(result="started", **ready)
            time.sleep(.15)
        raise Stop("尚未确认启动，请检查工作台/serve.log 和原端口，勿重复启动")



def active_apply(root, token, live):
    base = "http://127.0.0.1:" + str(int(live["port"]))
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def query(path, body=None, key=""):
        req = urllib.request.Request(base + "/api/update/" + path, data=body, headers={
            "X-VOC-Client": "workbench", "Origin": base, "X-VOC-Token": key, "Content-Type": "application/json"})
        with client.open(req, timeout=5) as r:
            return json.loads(r.read())
    old = query("status")
    need(old["session"] == live["session"], "服务与安装目录不匹配")
    query("apply", encode({"approval": token}), old["token"])
    for _ in range(180):
        time.sleep(1)
        try:
            seen = query("status")
            if seen["session"] != old["session"]:
                need(seen["last"] and seen["last"]["result"] == "updated" and (seen["version"] != old["version"] or seen["last"].get("verified")),
                     (seen["last"] or {}).get("message", "更新没有完成"))
                return seen["last"]
        except OSError:
            continue
    raise Stop("重启未确认，请检查本机状态，勿重复安装")


def main():
    if sys.argv[1:2] == ["run-job"] and os.name != "nt":
        root = Path(__file__).resolve().parents[1]
        d = state(root)
        with lock(d, "job"):
            need(not status(root)["pending"], "请先恢复中断的升级")
            env = dict(os.environ, VOC_JOB_LOCKED="1")
            sys.exit(subprocess.call(["/bin/bash", str(root / "工作台/voc2"), *sys.argv[2:]], cwd=root, env=env))
    parser = argparse.ArgumentParser(description="VOC 官方更新工具")
    parser.add_argument("action", choices=["start", "connect", "check", "apply", "later", "rollback", "recover", "status"])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--daily", action="store_true")
    parser.add_argument("--approve", default="")
    parser.add_argument("--version")
    parser.add_argument("--skill",type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    use_project_python(root)
    if args.action == "recover":
        need((root / "runs/voc-update/pending.json").is_file() or (enrolled(root) and shared_file("pending.json").is_file()), "没有待恢复的操作")
    else:
        current(root)
    d = state(root)
    if args.action == "start":
        return start_local(root)
    if args.action == "connect":
        with lock(d,"service"), lock(d), lock(d,"job"):
            busy(root)
            return joint(root).connect(root,args.skill)
    if args.action == "status":
        return status(root)
    if args.action == "check":
        return check(root, args.daily)
    if args.action == "later":
        return later(root, args.version,args.approve)
    with contextlib.ExitStack() as locks:
        try:
            locks.enter_context(lock(d, "service"))
        except Stop:
            live = read(d / "live.json")
            need(args.action == "apply" and live, "请先正常退出该工作台再恢复")
            return active_apply(root, args.approve, live)
        return operation(root, args.action, args.approve)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except Exception as error:
        sys.exit(failure(error))
