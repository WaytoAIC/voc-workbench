"""Offline regression for the two public GitHub release drivers."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/"工作台"))


@unittest.skipUnless(os.name=="posix" and importlib.util.find_spec("cryptography"),"POSIX signed updates only")
class Joint(unittest.TestCase):
    def test_confirm_and_rollback(self):
        import voc_update as u
        import wayto_pair as w
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,HOME=tmp):
            home=Path(tmp).resolve()
            root=home/"原工作台"
            skill=home/"独立技能"
            voc=u.read(BASE/u.INDEX)
            for n in list(u.verify(voc)["files"])+[u.INDEX,"lines.json"]:
                p=root/n
                p.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(BASE/n,p)
            # A foreign --root cannot control another installed copy.
            spec=importlib.util.spec_from_file_location("installed_voc",root/"工作台/voc_update.py")
            installed=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(installed)
            external,u=u,installed
            orig={n:n.encode() for n in w.FILES}
            orig["SKILL.md"]=b"---\nname: screenshot-to-skill\n---\n"
            orig["examples/order.json"]=u.encode([dict(id=i) for i in range(13)])
            for n,data in orig.items():
                (skill/n).parent.mkdir(parents=True,exist_ok=True)
                (skill/n).write_bytes(data)
            (skill/"个人笔记.md").write_text("留在本机")
            new=dict(orig)
            new[w.HOOK]=b"pass\n"
            new["SKILL.md"]+=b"new\n"
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,"w") as z:
                for n,b in new.items():
                    z.writestr(n,b)
            def manifest(v,files):
                return dict(version=v,files={n:u.sha(b) for n,b in files.items()},sizes={n:len(b) for n,b in files.items()})
            doc=dict(manifest("1.1.0",new),repo="WaytoAIC/"+w.SKILL,schema=1,notes=["new"],
                     previous=manifest("1.0.0",orig),zip_sha256=u.sha(buf.getvalue()))
            key=Ed25519PrivateKey.generate()
            env=dict(release=doc,signature=key.sign(u.encode(doc)).hex())
            with patch.object(w,"u",u), patch.object(w,"PUB",key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()), \
                 patch.object(w,"upstream",side_effect=lambda k:voc if k==w.VOC else env) as upstream, \
                 patch.object(w,"asset",return_value=buf.getvalue()) as download, \
                 patch.object(u,"probe"), patch.object(u,"scan_tasks"):
                w.connect(root,skill)
                with self.assertRaises(external.Stop):
                    external.check(root,True)
                offer=u.check(root,True)
                self.assertEqual(len(offer["updates"]),1)
                self.assertTrue(u.check(root,True)["muted"])
                self.assertEqual(upstream.call_count,3)
                self.assertFalse(download.called)
                result=u.operation(root,"apply",offer["approval"])
                self.assertEqual(result["verified"],[w.SKILL])
                self.assertEqual((skill/"SKILL.md").read_bytes(),new["SKILL.md"])
                self.assertTrue(u.check(root,True)["muted"])
                u.operation(root,"rollback",result["backup"])
                self.assertEqual((skill/"SKILL.md").read_bytes(),orig["SKILL.md"])
                self.assertEqual((skill/"个人笔记.md").read_text(),"留在本机")
                self.assertFalse((skill/w.HOOK).exists())
                (skill/"SKILL.md").write_text("edited")
                with self.assertRaisesRegex(u.Stop,"冲突"):
                    u.check(root)
