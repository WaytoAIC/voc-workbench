"""Local, single-user WaytoAIC update coordinator. No daemon or network listener."""
import argparse
import copy
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid
from contextlib import contextmanager
from urllib.parse import urlsplit

if __package__:
    from . import channel
else:
    import channel
canonical, checked_name, digest = channel.canonical, channel.checked_name, channel.digest
file_info, inventory, location = channel.file_info, channel.inventory, channel.location
atomic, get, M_LIMIT, read = channel.atomic, channel.get, channel.M_LIMIT, channel.read
require, save = channel.require, channel.save
Ed25519PublicKey, InvalidSignature = channel.Ed25519PublicKey, channel.InvalidSignature

# Trusted host adapters are provided by code, never loaded from channel metadata.
DRIVERS = {}

SCHEMA = 1
RUNTIME = ("wayto/start.py", "wayto/fleet.py", "wayto/channel.py")
TAG = "wayto/product.json"


def mark(value):
    return digest(canonical(value))


def today():
    return datetime.date.today().isoformat()


def folder(p):
    require(not p.is_symlink(), "拒绝链接目录 " + p.name)
    p.mkdir(exist_ok=True, mode=0o700)
    return p


def home():
    return folder(folder(Path.home()/".waytoaic")/"updates-v1")


@contextmanager
def mutex(path, shared=False):
    require(not path.is_symlink(), "锁文件异常")
    with path.open("a") as f:
        try:
            fcntl.flock(f, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("正在使用或更新，请稍后重试")
        yield


def clean_url(url):
    u = urlsplit(url)
    require(u.hostname and not u.username and not u.password and not u.query and not u.fragment
            and (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "::1")))
            and ".." not in u.path.split("/") and not url.endswith("/"), "渠道须为 HTTPS 根地址，本机演练可用回环地址")


class Policy:
    def __init__(self, spec):
        self.spec = spec
        require(set(spec) == {"id", "name", "kind", "feed", "key", "allow", "required",
                              "entry", "probe", "busy", "guide"}, "产品登记字段不匹配")
        self.APP = spec["id"]
        require(re.fullmatch("[a-z][a-z0-9-]{1,60}", self.APP), "产品标识不合法")
        for field in ("name", "kind"):
            require(0 < len(spec[field]) < 100 and spec[field].isprintable(), "产品名称或类型异常")
        clean_url(spec["feed"])
        require(re.fullmatch("[0-9a-f]{64}", spec["key"]), "须预置发行公钥")
        self.allow = set(spec["allow"])
        self.REQUIRED = set(spec["required"])
        require(self.REQUIRED and self.REQUIRED <= self.allow and len(self.allow) == len(spec["allow"]),
                "明确列出受管文件与必要文件")
        for n in self.allow:
            first = checked_name(n).split("/")[0].casefold()
            require(first not in {"wayto","runs","data","memory","credentials","secrets","品线","用户数据",
                                  "node_modules","venv","backups","logs"} and
                    not n.lower().endswith((".key",".pem",".sqlite",".sqlite3",".db",".env")) and
                    Path(n).name.lower() not in ("credentials.json","lines.json","secrets.json"), "保留路径 "+n)
        inventory(self, {n:["0"*64,0,420] for n in self.allow})
        for field in ("entry","probe"):
            n = spec[field]
            require(n is None or (n in self.REQUIRED and n.endswith(".py")), "入口和探针须为指定的本地 Python 文件")
        require(spec["guide"] is None or spec["guide"] in self.REQUIRED, "AI 说明文件未登记")
        if spec["busy"]:
            require(checked_name(spec["busy"]) not in self.allow, "忙碌标记不能被更新")
        self.url = spec["feed"] + "/" + self.APP

    def managed(self, name):
        return name in self.allow

    def verify(self, signed):
        doc = signed["manifest"]
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.spec["key"])).verify(
            bytes.fromhex(signed["signature"]), canonical(doc))
        require(doc["schema"] == SCHEMA and doc["app"] == self.APP and doc["policy"] == mark(self.spec)
                and type(doc["seq"]) is int and doc["seq"] > 0, "渠道或授权范围发生变化，需重新审核")
        require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", doc["version"]) and
                doc["notes"].isprintable() and len(doc["notes"]) <= 500, "版本或说明格式不正确")
        inventory(self, doc["files"])
        return doc


def validate_root(root, d):
    require(root.is_absolute() and root.is_dir() and root.resolve() == root and root != Path.home()
            and not (root/".git").exists() and root != d and root not in d.parents and d not in root.parents,
            "安装目录不可用，需选择独立安装副本")


def disk(root, names):
    return {n:file_info(location(root, n)) for n in sorted(names)}


def inspect_item(d, item):
    spec = item["spec"]
    driver = spec.get("driver")
    require(not driver or driver in DRIVERS, "请使用已登记的联合更新入口")
    p = DRIVERS[driver](spec) if driver else Policy(spec)
    root = Path(item["root"])
    validate_root(root, d)
    if not driver:
        require(disk(root, [*RUNTIME, TAG]) == item["runtime"], "本地启动器或登记卡变动 "+p.APP)
    doc = p.verify(item["current"])
    return p, root, doc


def idle(root, p):
    flag = p.spec["busy"]
    if flag:
        require(not location(root, flag).exists(), p.APP+" 正在处理任务")


def probe(root, p, doc):
    require(disk(root,doc["files"]) == doc["files"], p.APP+" 文件不匹配")
    if hasattr(p,"probe"):
        return p.probe(root,doc)
    for name in doc["files"]:
        path = location(root, name)
        if name.endswith(".py"):
            compile(path.read_bytes(), name, "exec")
        elif name.endswith(".json"):
            read(path)
    if p.spec["probe"]:
        result = subprocess.run([sys.executable, "-I", "-B", str(location(root,p.spec["probe"]))],
                                cwd=root, timeout=30, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env={"PATH":os.defpath,"HOME":str(Path.home())})
        require(result.returncode == 0, p.APP+" 业务验收未通过")
    return p.APP


def load_registry(d):
    if not (d/"registry.json").exists():
        return {}
    return read(d/"registry.json")


def install(d, roots):
    items = load_registry(d)
    new = []
    for root in roots:
        root = Path(root).absolute()
        validate_root(root, d)
        tag = read(location(root, TAG))
        p = Policy(tag["spec"])
        key = p.APP
        if key in items:
            require(items[key]["root"] == str(root), "已有同名产品，禁止替换 "+key)
            inspect_item(d,items[key])
            continue
        for other in items.values():
            path = Path(other["root"])
            require(root != path and root not in path.parents and path not in root.parents, "安装目录不能重叠")
        runtime = disk(root, [*RUNTIME, TAG])
        require(all(runtime.values()), "缺少启动器")
        item = dict(root=str(root), spec=p.spec, current=tag["baseline"], runtime=runtime)
        _, _, doc = inspect_item(d,item)
        probe(root,p,doc)
        item["high"] = [doc["seq"], mark(doc)]
        items[key] = item
        new.append(key)
    save(d/"registry.json", items)
    return dict(result="registered", added=new, products=versions(items))


def versions(items):
    return {k:v["current"]["manifest"]["version"] for k,v in items.items()}


def later_than(a,b):
    return tuple(map(int,a.split("."))) > tuple(map(int,b.split(".")))


def describe(err):
    if isinstance(err, InvalidSignature):
        return "签名未通过"
    if isinstance(err, ValueError) and not isinstance(err,json.JSONDecodeError):
        return str(err)[:220]
    return type(err).__name__ + "，检查未完成"


def scan(d, items):
    batch, errors = {}, {}
    for key, item in sorted(items.items()):
        try:
            p, root, old = inspect_item(d, item)
            latest = p.latest() if hasattr(p,"latest") else json.loads(get(p.url, "latest.json", M_LIMIT))
            doc = p.verify(latest)
            seq, h = item["high"]
            require(doc["seq"] > seq or [doc["seq"],mark(doc)] == [seq,h], "版本倒退或同序号内容改变")
            if old == doc:
                continue
            require(doc["seq"] > old["seq"] and later_than(doc["version"],old["version"]), "拒绝旧版或同版本替换")
            names = set(old["files"]) | set(doc["files"])
            actual = disk(root, names)
            conflicts = [n for n,v in actual.items() if v != old["files"].get(n)]
            require(not conflicts, "本地修改冲突 " + ", ".join(conflicts))
            idle(root,p)
            changed = [n for n,v in actual.items() if v != doc["files"].get(n)]
            batch[key] = dict(signed=latest, before=actual, summary=dict(id=key,name=p.spec["name"],
                kind=p.spec["kind"],installed=old["version"],version=doc["version"],notes=doc["notes"],
                changed=changed, removed=[n for n in changed if n not in doc["files"]]))
        except Exception as exc:
            errors[key] = describe(exc)
    return batch, errors


def preview(d, daily):
    items = load_registry(d)
    require(items, "尚未登记产品")
    fp = mark(items)
    date = today()
    cache = d/"check.json"
    if daily and cache.exists():
        past = read(cache)
        if past["day"] == date and past["registry"] == fp:
            return dict(result="muted", day=date, checked=len(items), cached=True,
                        previous=past["result"], errors=past.get("errors",{}))
    batch, errors = scan(d,items)
    result = "blocked" if errors else ("upgrade" if batch else "current")
    report = dict(day=date,registry=fp,checked=len(items),result=result,errors=errors,
                  updates=[v["summary"] for v in batch.values()])
    if result == "upgrade":
        report["nonce"] = uuid.uuid4().hex
        report["approval"] = mark([date,fp,report["nonce"],batch])
    save(cache,report)
    return report


def object_path(d, filehash):
    require(re.fullmatch("[a-f0-9]{64}",filehash), "对象摘要不合法")
    return location(d,"objects/"+filehash)


def store_object(b, info, data):
    require(len(data)==info[1] and digest(data)==info[0], "文件内容校验失败")
    path = object_path(b,info[0])
    if not path.exists():
        atomic(path,data)
    require(digest(path.read_bytes()) == info[0], "本地暂存校验失败")


def stage(d, items, batch, b):
    after = copy.deepcopy(items)
    changes = []
    for key, offer in batch.items():
        p, root, old = inspect_item(d,items[key])
        doc = p.verify(offer["signed"])
        bundle = p.download(offer["signed"]) if hasattr(p,"download") else None
        for n in offer["summary"]["changed"]:
            prev, nxt = offer["before"][n], doc["files"].get(n)
            if prev:
                store_object(b,prev,location(root,n).read_bytes())
            if nxt and not object_path(b,nxt[0]).exists():
                store_object(b,nxt,bundle[n] if bundle is not None else get(p.url,"objects/"+nxt[0],nxt[1]))
            changes.append([key,n,prev,nxt])
        after[key].update(current=offer["signed"], high=[doc["seq"],mark(doc)])
    return dict(before=items,after=after,changes=changes,ids=list(batch))


def set_file(root, n, src, dst, b):
    path = location(root,n)
    data = None if not dst else object_path(b,dst[0]).read_bytes()
    require(not dst or digest(data)==dst[0], "暂存内容变化")
    require(file_info(path)==src, "并发修改，已停止 "+n)
    if dst:
        atomic(path,data,dst[2])
    else:
        path.unlink()


def ready(d, tx, backwards=False, partial=False):
    # Validate the entire selection before touching any product, including on recovery.
    for key in tx["ids"]:
        p,root,old = inspect_item(d,tx["before"][key])
        new = p.verify(tx["after"][key]["current"])
        idle(root,p)
        if hasattr(p,"pre_write"):
            p.pre_write(root)
        for k,n,prev,nxt in tx["changes"]:
            if k != key:
                continue
            require(n in p.allow and nxt==new["files"].get(n) and prev==old["files"].get(n), "备份清单不匹配")
            now = file_info(location(root,n))
            require(now == (nxt if backwards else prev) or (partial and now==prev), "发现新的本地改动 "+n)
        if not partial:
            expected = new["files"] if backwards else old["files"]
            require(disk(root,expected)==expected, "本地有改动 "+key)


def stamp(d, items, result):
    save(d/"check.json",dict(day=today(),registry=mark(items),result=result))


def backup(d, txid):
    require(re.fullmatch("[0-9a-f]{32}",txid), "备份编号错误")
    return folder(folder(d/"backups")/txid)


def restore(d, txid, manual=False):
    b = backup(d,txid)
    tx = read(b/"journal.json")
    installed = load_registry(d)
    previous = copy.deepcopy(tx["before"])
    if manual:
        for k in tx["ids"]:
            previous[k]["high"] = tx["after"][k]["high"]
        require(installed in (tx["after"],previous), "安装清单已改变，请核对备份")
    else:
        require(installed in (previous,tx["after"]), "登记清单与中断记录不符")
    ready(d,tx,True,True)
    for _,_,prev,_ in tx["changes"]:
        require(not prev or digest(object_path(b,prev[0]).read_bytes()) == prev[0], "原文件备份损坏")
    for key,n,prev,nxt in reversed(tx["changes"]):
        root = Path(previous[key]["root"])
        if file_info(location(root,n)) != prev:
            set_file(root,n,nxt,prev,b)
    for k in tx["ids"]:
        p,root,old = inspect_item(d,previous[k])
        probe(root,p,old)
    save(d/"registry.json",previous)
    stamp(d,previous,"rolled_back")
    result = dict(result="rolled_back" if manual else "recovered", backup=txid,products=versions(previous))
    save(d/"last.json",result)
    (d/"pending.json").unlink()
    return result


def apply_all(d, token):
    items = load_registry(d)
    offer = read(d/"check.json")
    require(offer["result"]=="upgrade" and token and token==offer["approval"] and
            offer["day"]==today() and offer["registry"]==mark(items),"确认已失效，请重新检查")
    stamp(d,items,"consumed")
    batch,errors = scan(d,items)
    require(not errors and batch and token==mark([today(),mark(items),offer["nonce"],batch]),
            "版本、文件或使用状态已变，请重新检查 "+str(errors))
    tid = uuid.uuid4().hex
    b = backup(d,tid)
    tx = stage(d,items,batch,b)
    ready(d,tx)
    save(b/"journal.json",tx)
    save(d/"pending.json",dict(backup=tid,manual=False))
    try:
        for key,n,prev,nxt in tx["changes"]:
            set_file(Path(items[key]["root"]),n,prev,nxt,b)
        for key in tx["ids"]:
            p,root,doc = inspect_item(d,tx["after"][key])
            probe(root,p,doc)
        save(d/"registry.json",tx["after"])
        stamp(d,tx["after"],"current")
        result=dict(result="updated",products=versions(tx["after"]),verified=tx["ids"],
                    files=len(tx["changes"]),backup=tid)
        save(d/"last.json",result)
        (d/"pending.json").unlink()
        return result
    except BaseException as e:
        restore(d,tid)
        raise ValueError("本批升级失败，已恢复原版 "+describe(e)) from e


def run(d, action, token=None, daily=False, roots=()):
    with mutex(d/"registry.lock"):
        pending = d/"pending.json"
        if action=="status":
            return dict(products=versions(load_registry(d)),pending=read(pending) if pending.exists() else None,
                        last=read(d/"last.json") if (d/"last.json").exists() else None)
        if action=="recover":
            info=read(pending)
            with mutex(d/"active.lock"):
                return restore(d,info["backup"],info["manual"])
        require(not pending.exists(), "上次更新未完成，先执行 recover")
        if action=="install":
            return install(d,roots)
        if action=="check":
            return preview(d,daily)
        if action=="later":
            report=read(d/"check.json")
            require(report["result"]=="upgrade" and report["approval"]==token, "请重新检查")
            stamp(d,load_registry(d),"later")
            return dict(result="later")
        with mutex(d/"active.lock"):
            if action=="apply":
                return apply_all(d,token)
            if action=="rollback":
                require(read(d/"last.json").get("result")=="updated" and read(d/"last.json")["backup"]==token,
                        "只允许确认最近成功批次")
                tx=read(backup(d,token)/"journal.json")
                require(load_registry(d)==tx["after"], "安装清单已变化")
                ready(d,tx,True)
                save(pending,dict(backup=token,manual=True))
                return restore(d,token,True)
        raise ValueError("未知操作")


def output(value):
    print(json.dumps(value,ensure_ascii=False),flush=True)


def use(d, root, argv):
    # A launch can join an active run, but never overlap replacing the programs.
    item=read(location(root,TAG))
    key=item["spec"]["id"]
    report=run(d,"check",daily=True)
    if report["result"]=="upgrade":
        if not sys.stdin.isatty():
            output(report)
            return
        print("WaytoAIC 发现以下更新，原有业务数据保留。")
        for row in report["updates"]:
            print(row["name"],row["installed"],"→",row["version"],row["notes"])
            print("变动",", ".join(row["changed"]),"  删除",", ".join(row["removed"]) or "无")
        yes=input("现在全部升级吗？[y/N] ").strip().lower() in ("y","yes","确认","全部升级")
        output(run(d,"apply" if yes else "later",report["approval"]))
    elif report["result"]=="blocked":
        output(report)
    with mutex(d/"active.lock",shared=True):
        require(not (d/"pending.json").exists(),"有未恢复更新")
        items=load_registry(d)
        require(key in items and items[key]["root"]==str(root),"请先在此安装目录登记")
        p,_,doc=inspect_item(d,items[key])
        if not p.spec["entry"]:
            output(dict(result="ready",id=key,version=doc["version"],guide=p.spec["guide"]))
            return
        entry=location(root,p.spec["entry"])
        raise SystemExit(subprocess.call([os.environ.get("WAYTO_HOST_PYTHON",sys.executable),"-B",str(entry),*argv],cwd=root))


def main(root):
    parser=argparse.ArgumentParser(description="WaytoAIC 统一更新")
    sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("install").add_argument("roots",nargs="*",type=Path)
    sub.add_parser("check").add_argument("--daily",action="store_true")
    for name in ("apply","later","rollback"):
        sub.add_parser(name).add_argument("--approve",required=True)
    for name in ("recover","status"):
        sub.add_parser(name)
    sub.add_parser("use").add_argument("args",nargs=argparse.REMAINDER)
    args=parser.parse_args()
    try:
        d=home()
        if args.action=="use":
            return use(d,root,args.args)
        result=run(d,args.action,getattr(args,"approve",None),getattr(args,"daily",False),
                   [root]+[r.resolve() for r in getattr(args,"roots",[])])
        output(result)
    except Exception as e:
        output(dict(result="stopped",reason=describe(e)))
        raise SystemExit(1)
