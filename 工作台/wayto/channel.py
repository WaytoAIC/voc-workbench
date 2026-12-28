"""WaytoAIC local app updates. Only the local profile decides what may be written."""
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata
import urllib.request
import urllib.error
from urllib.parse import urlsplit
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

META = ".waytoaic-update"
LIMIT = 16 * 1024 * 1024
M_LIMIT = 3 * 1024 * 1024
def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()

def digest(b):
    return hashlib.sha256(b).hexdigest()

def atomic(p, data, mode=0o600):
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".update-")
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(fd,mode)
            f.write(data)
            f.flush()
            os.fsync(fd)
        os.replace(tmp,p)
    finally:
        Path(tmp).unlink(missing_ok=True)

def save(p, value):
    atomic(p,canonical(value))

def read(p):
    return json.loads(p.read_bytes())

def checked_name(name):
    require(isinstance(name,str) and 0<len(name)<480 and "\\" not in name and ":" not in name
            and name.isprintable() and all(s not in ("",".","..") and not s.startswith(".")
            for s in name.split("/")), "unsafe relative path")
    return name

def location(root, name):
    p = root
    for part in checked_name(name).split("/"):
        p = p/part
        require(not p.is_symlink(), "symlink blocked: "+name)
    require(not p.exists() or (p.is_file() and p.stat().st_nlink==1), "not an independent file: "+name)
    return p

def file_info(p):
    if not p.exists():
        return None
    st = p.stat()
    require(st.st_size<=LIMIT and stat.S_ISREG(st.st_mode), "invalid file size or type: "+p.name)
    return [digest(p.read_bytes()),st.st_size,stat.S_IMODE(st.st_mode)]

def inventory(profile, paths):
    require(0<len(paths)<=3000,"empty or large manifest")
    norm=set()
    for n, item in paths.items():
        checked_name(n)
        k=unicodedata.normalize("NFC",n).casefold()
        require(k not in norm and profile.managed(n), "unmanaged or duplicate path: "+n)
        norm.add(k)
        require(isinstance(item,list) and len(item)==3 and re.fullmatch("[0-9a-f]{64}",item[0])
                and type(item[1]) is int and 0<=item[1]<=LIMIT and item[2] in (0o644,0o755),"invalid metadata")
    require(sum(i[1] for i in paths.values())<=128*1024*1024,"package over limit")
    require(profile.REQUIRED<=paths.keys(),"required application components missing")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        raise ValueError("redirect refused")

def get(base, suffix, cap):
    parsed=urlsplit(base)
    require(parsed.hostname and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment,
            "use a clean feed URL")
    local=parsed.scheme=="http" and parsed.hostname in ("127.0.0.1","::1")
    require(local or parsed.scheme=="https","HTTPS required except loopback")
    handlers=[NoRedirect()]
    if local:
        handlers.append(urllib.request.ProxyHandler({}))
    with urllib.request.build_opener(*handlers).open(base.rstrip("/")+"/"+suffix,timeout=18) as r:
        body=r.read(cap+1)
        require(r.status==200 and len(body)<=cap,"bad response")
        return body
