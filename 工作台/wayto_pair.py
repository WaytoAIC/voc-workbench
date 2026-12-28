"""GitHub Release drivers for the shared per-user WaytoAIC registry."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import voc_update as u
from wayto import fleet as f
from wayto.channel import Ed25519PublicKey, read, save, require, location

VOC = "voc-workbench"
SKILL = "screenshot-to-skill"
PUB = "e8c386dbaade913e8e6aa3e37133508d9633f4f22d260836f5eecc2bd31cc5cf"
FILES = {"SKILL.md","LICENSE.md","agents/openai.yaml","examples/order.json","examples/order.cjs",
         "examples/replay.cjs","examples/为什么能复刻.html","references/delivery.md",
         "references/principle.md","references/testing.md","scripts/compare.cjs","tests/check.cjs"}
HOOK = "scripts/wayto.py"


def signed_skill(env):
    doc=env["release"]
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUB)).verify(bytes.fromhex(env["signature"]),u.encode(doc))
    require(doc["repo"]=="WaytoAIC/"+SKILL and doc["schema"]==1, "Skill 发行渠道不符")
    require(set(doc["files"])==FILES|{HOOK},"Skill 程序范围发生变化")
    return doc


def fetch(url,binary=False):
    for attempt in range(2):
        try:
            return u.fetch(url,binary)
        except u.Stop:
            if attempt:
                raise
            time.sleep(1)


def asset(key,version,name,meta=None):
    u.version(version)
    base="https://api.github.com/repos/WaytoAIC/"+key+"/releases"
    try:
        return fetch("https://github.com/WaytoAIC/"+key+"/releases/download/v"+version+"/"+name,True)
    except u.Stop:
        info=meta or json.loads(fetch(base+"/tags/v"+version))
        ids=[str(a["id"]) for a in info["assets"] if a["name"]==name]
        require(len(ids)==1 and ids[0].isdigit(),"缺少正式版附件")
        return fetch(base+"/assets/"+ids[0],True)


def upstream(key):
    require(key in (VOC, SKILL), "未登记的正式版渠道")
    try:
        raw = u.fetch("https://api.github.com/repos/WaytoAIC/" + key + "/releases/latest")
    except u.Stop:
        name = u.INDEX if key == VOC else "skill-release.json"
        url = "https://github.com/WaytoAIC/" + key + "/releases/latest/download/" + name
        fallback = json.loads(fetch(url, True))
        doc = u.verify(fallback) if key == VOC else signed_skill(fallback)
        u.version(doc["version"])
        return fallback
    meta = json.loads(raw)
    tag=meta["tag_name"]
    require(tag.startswith("v") and not meta["draft"] and not meta["prerelease"],"未找到正式版")
    name=u.INDEX if key==VOC else "skill-release.json"
    env=json.loads(asset(key,tag[1:],name,meta))
    require("v"+env["release"]["version"]==tag,"标签与内容不一致")
    return env


class Release:
    def __init__(self,spec):
        self.spec=spec
        self.APP=spec["id"]
        require(self.APP in (VOC,SKILL) and spec["driver"]==self.APP,"非法产品")
        self.voc=self.APP==VOC
        self.allow={u.INDEX} if self.voc else FILES|{HOOK}

    def project(self,env,legacy=False):
        doc=u.verify(env) if self.voc else signed_skill(env)
        if legacy:
            require(not self.voc,"不支持的基线")
            doc=doc["previous"]
            require(set(doc["files"])==FILES and doc["version"]=="1.0.0","旧版 Skill 不符")
        v=doc["version"]
        major,minor,patch=u.version(v)
        sizes=doc["sizes"]
        require(set(sizes)==set(doc["files"]) and all(type(n) is int and 0<=n<=u.LIMIT for n in sizes.values()),
                "缺少发布文件大小")
        if self.voc:
            self.allow.update(doc["files"])
        files={}
        for name,h in doc["files"].items():
            mode=self.spec["modes"].get(name,0o755 if name=="工作台/voc2" else 0o644)
            require(mode in (0o600,0o644,0o700,0o755),"不支持的文件权限")
            files[name]=[h,sizes[name],mode]
        if self.voc:
            raw=self.index(env)
            files[u.INDEX]=[u.sha(raw),len(raw),self.spec["modes"][u.INDEX]]
        return dict(app=self.APP,version=v,seq=major*10**12+minor*10**6+patch,files=files,
                    notes=" ".join(doc.get("notes",[])),archive=doc.get("zip_sha256"))

    def index(self,env):
        return u.encode(env)+(b"\n" if self.spec.get("newline") else b"")

    def wrap(self,env,legacy=False):
        return dict(source=env,legacy=legacy,manifest=self.project(env,legacy))

    def verify(self,signed):
        doc=self.project(signed["source"],signed["legacy"])
        require(doc==signed["manifest"],"本地登记内容与签名不符")
        return doc

    def latest(self):
        try:
            return self.wrap(upstream(self.APP))
        except u.Stop as exc:
            raise ValueError(str(exc)) from exc

    def download(self,signed):
        doc=self.verify(signed)
        env=signed["source"]
        name=u.PACKAGE if self.voc else "skill-update.zip"
        data=u.payload(env["release"],asset(self.APP,doc["version"],name))
        if self.voc:
            data[u.INDEX]=self.index(env)
        return data

    def pre_write(self,root):
        if self.voc:
            u.busy(root)

    def probe(self,root,doc):
        if self.voc:
            u.probe(root)
        else:
            require("name: screenshot-to-skill" in (root/"SKILL.md").read_text(encoding="utf-8"),"Skill 入口不符")
            rows=read(root/"examples/order.json")
            require(len(rows)==13 and any(str(r["id"])=="10" for r in rows),"采购案例不完整")
            if HOOK in doc["files"]:
                compile((root/HOOK).read_bytes(),HOOK,"exec")
        return self.APP


f.DRIVERS.update({VOC:Release,SKILL:Release})


def item(root, key, env):
    is_voc=key==VOC
    spec=dict(driver=key,id=key,name="VOC 工作台" if is_voc else "看图复刻工具",
              kind="工作台" if is_voc else "Skill",busy="runs/voc-update/busy" if is_voc else "wayto-busy.flag",modes={})
    if is_voc:
        raw=location(root,u.INDEX).read_bytes()
        spec["newline"]=raw.endswith(b"\n")
    policy=Release(spec)
    legacy=not is_voc and not location(root,HOOK).exists()
    if not is_voc and not legacy:
        current=signed_skill(env)
        def matches(doc):
            return all(location(root, n).is_file() and u.sha(location(root, n).read_bytes()) == h
                       for n, h in doc["files"].items())

        if not matches(current):
            for prior in ("1.1.1", "1.1.0"):
                if u.version(prior) >= u.version(current["version"]):
                    continue
                earlier = json.loads(asset(SKILL, prior, "skill-release.json"))
                doc = signed_skill(earlier)
                require(doc["version"] == prior, "Skill 历史版本与签名不符")
                if matches(doc):
                    env = earlier
                    break
            else:
                raise ValueError("Skill 程序有本地修改或版本未知，已保留原文件")
    doc=policy.project(env,legacy) if not is_voc else u.verify(env)
    for n in list(doc["files"])+([u.INDEX] if is_voc else []):
        meta=f.file_info(location(root,n))
        require(meta,"缺少文件 "+n)
        spec["modes"][n]=meta[2]
    current=policy.wrap(env,legacy)
    doc=policy.verify(current)
    f.probe(root,policy,doc)
    return dict(root=str(root),spec=spec,current=current,high=[doc["seq"],f.mark(doc)])


def connect(root,skill):
    require(skill and skill.is_dir() and not skill.is_symlink(),"请选择独立安装的看图复刻工具目录")
    d=f.home()
    skill=skill.resolve()
    with f.mutex(d/"registry.lock"), f.mutex(d/"active.lock"):
        require(not (d/"pending.json").exists() and not (u.state(root)/"pending.json").exists(),"先完成上一次恢复")
        items=f.load_registry(d)
        for key,path in ((VOC,root),(SKILL,skill)):
            f.validate_root(path,d)
            existing=items.get(key)
            if existing:
                require(existing["root"]==str(path),"已经登记另一份 "+key)
                f.inspect_item(d,existing)
                continue
            for other in items.values():
                q=Path(other["root"])
                require(path!=q and path not in q.parents and q not in path.parents,"安装目录不能重叠")
            env=read(root/u.INDEX) if key==VOC else upstream(key)
            items[key]=item(path,key,env)
        save(d/"registry.json",items)
    return dict(result="connected",products=f.versions(items),next="check")


def status():
    return f.run(f.home(),"status")


def preview(root,daily):
    result=f.run(f.home(),"check",daily=daily)
    if result["result"]=="muted":
        return dict(result,muted=True)
    if result["result"]=="blocked":
        raise u.Stop("整批暂停，请检查 "+str(result["errors"]))
    if result["result"]!="upgrade":
        return result
    rows=result["updates"]
    v=next((r["version"] for r in rows if r["id"]==VOC),u.VERSION)
    result.update(installed=u.VERSION,version=v,conflicts=[],
        notes=[r["name"]+" "+r["installed"]+" → "+r["version"]+"  "+r["notes"] for r in rows],
        changed=[r["name"]+" / "+n for r in rows for n in r["changed"]],
        removed=[r["name"]+" / "+n for r in rows for n in r["removed"]])
    return result


def offer():
    return read(f.home()/"check.json")


def execute(root,action,token):
    d=f.home()
    if action=="later":
        token=token or offer().get("approval")
    if action in ("apply","recover","rollback"):
        u.busy(root)
    try:
        result=f.run(d,action,token)
    except Exception as exc:
        raise u.Stop(f.describe(exc)) from exc
    if "products" in result:
        result["version"]=result["products"][VOC]
    return result
