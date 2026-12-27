"""Small local fixtures only. No business data, signing secret or external network needed."""
import copy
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

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "工作台"))
import voc_update as u


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "签名验收需要 cryptography")
class UpdateTests(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "模拟安装"
        self.root.mkdir()
        self.key = Ed25519PrivateKey.generate()
        pub = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        self.mock("PUBLIC_KEY", pub)
        self.old = {n: (n + "\n").encode() for n in u.REQUIRED - {"工作台/update-ui.js"}}
        self.old["工作台/old.js"] = b"retired"
        for name, data in self.old.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        self.extra = ["lines.json", ".env", "品线/一号/voc.config.json", "品线/一号/数据/loop_state.json", "自制.md"]
        for name in self.extra:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"private-local")
        self.v = "1.2.3"
        self.data = {n: (n + "\n").encode() for n in u.REQUIRED}
        self.data["工作台/serve.py"] += b"new"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, data in self.data.items():
                z.writestr(n, data)
        self.zip = buf.getvalue()
        self.doc = {"repo": u.REPO, "schema": 1, "version": self.v, "notes": ["demo"],
                    "files": {n: u.sha(b) for n, b in self.data.items()}, "zip_sha256": u.sha(self.zip),
                    "history": {"1.2.2": {n: u.sha(b) for n, b in self.old.items()}}}
        self.latest = self.mock("latest", return_value=(self.v, {}))
        self.mock("asset", side_effect=lambda v, n, meta: self.envelope() if n == u.INDEX else self.zip)
        self.mock("scan_tasks", return_value=None)
        self.probe = self.mock("probe", return_value=None)

    def mock(self, name, *args, **kw):
        ctx = patch.object(u, name, *args, **kw)
        self.addCleanup(ctx.stop)
        return ctx.start()

    def envelope(self):
        return u.encode({"release": self.doc, "signature": self.key.sign(u.encode(self.doc)).hex()})

    def apply(self):
        return u.operation(self.root, "apply", u.check(self.root)["approval"])

    def test_daily(self):
        r = u.check(self.root, True)
        self.assertEqual(r["result"], "upgrade")
        u.later(self.root, self.v)
        self.assertTrue(u.check(self.root, True)["muted"])
        self.assertEqual(self.latest.call_count, 1)
        self.assertFalse(u.check(self.root).get("muted"))
        self.mock("today", return_value="2099-01-01")
        self.assertFalse(u.check(self.root, True).get("muted"))
        self.assertEqual(self.latest.call_count, 3)

    def test_completed_install_counts_as_check(self):
        self.apply()
        self.latest.reset_mock()
        self.assertTrue(u.check(self.root, True)["cached"])
        self.latest.assert_not_called()
        self.mock("today", return_value="2099-01-01")
        self.assertEqual(u.check(self.root, True)["result"], "current")
        self.latest.assert_called_once()

    def test_process_access_failure_keeps_original_files(self):
        for error in [PermissionError(), u.subprocess.TimeoutExpired("ps", 5),
                      u.subprocess.CalledProcessError(1, "ps")]:
            with self.subTest(error=error), patch.object(u, "scan_tasks", side_effect=error):
                with self.assertRaisesRegex(u.Stop, "无法核实"):
                    self.apply()
                self.assertFalse((self.root / u.INDEX).exists())
                self.assertFalse(u.status(self.root)["pending"])
                self.assertIn("查询本机进程", u.status(self.root)["last"]["message"])
                for name, data in self.old.items():
                    self.assertEqual((self.root / name).read_bytes(), data)
        # Also reject an inaccessible process table at the final pre-write check.
        with patch.object(u, "scan_tasks", side_effect=[None, PermissionError()]):
            with self.assertRaisesRegex(u.Stop, "无法核实"):
                self.apply()
        self.assertFalse(list(u.state(self.root).glob("*/backup.json")))

    def test_offline(self):
        self.latest.side_effect = u.Stop("offline")
        for i in range(2):
            with self.assertRaisesRegex(u.Stop, "offline"):
                u.check(self.root, True)
        self.assertEqual(self.latest.call_count, 1)

    def test_crlf_and_rollback(self):
        fp = self.root / "工作台/serve.py"
        raw = fp.read_bytes().replace(b"\n", b"\r\n")
        fp.write_bytes(raw)
        tx = self.apply()["backup"]
        self.assertFalse((self.root / "工作台/old.js").exists())
        self.assertEqual(u.check(self.root)["result"], "current")
        u.operation(self.root, "rollback", tx)
        self.assertTrue((self.root / "工作台/old.js").exists())
        self.assertEqual(fp.read_bytes(), raw)
        self.assertFalse((self.root / u.INDEX).exists())
        for n in self.extra:
            self.assertEqual((self.root / n).read_bytes(), b"private-local")

    def test_conflict(self):
        plan = u.check(self.root)
        fp = self.root / "工作台/serve.py"
        fp.write_bytes(b"user changes")
        with self.assertRaisesRegex(u.Stop, "重新检查"):
            u.operation(self.root, "apply", plan["approval"])
        with self.assertRaisesRegex(u.Stop, "自己的改动"):
            self.apply()
        self.assertEqual(fp.read_bytes(), b"user changes")

    def test_no_replay_or_corrupt_archive(self):
        plan = u.check(self.root)
        self.doc["notes"] = ["amended"]
        with self.assertRaisesRegex(u.Stop, "重新检查"):
            u.operation(self.root, "apply", plan["approval"])
        self.zip += b"corrupt"
        with self.assertRaisesRegex(u.Stop, "校验"):
            self.apply()

    def test_signature_paths(self):
        bad = json.loads(self.envelope())
        bad["release"]["notes"] = []
        with self.assertRaisesRegex(u.Stop, "签名"):
            u.verify(bad)
        for path in ["../x", ".env", "品线/一号/data.py", "docs/../app.js", "lines.json", "工作台/COM1.js",
                     "工作台/数据/a.md", "skills/评论闭环/结果/notes.md", "docs/runs/x.md"]:
            self.assertFalse(u.managed(path))

    def test_busy_and_probe_failure(self):
        token = u.check(self.root)["approval"]
        with u.lock(u.state(self.root), "job"):
            with self.assertRaises(u.Stop):
                u.operation(self.root, "apply", token)
        self.probe.side_effect = RuntimeError("bad")
        with self.assertRaisesRegex(u.Stop, "已恢复"):
            self.apply()
        self.assertFalse((self.root / u.INDEX).exists())
        for n, content in self.old.items():
            self.assertEqual((self.root / n).read_bytes(), content)

    def test_recovery(self):
        tx = self.apply()["backup"]
        u.save(u.state(self.root) / "pending.json", tx)
        u.operation(self.root, "recover", "")
        self.assertFalse(u.status(self.root)["pending"])
        self.assertEqual((self.root / "工作台/serve.py").read_bytes(), self.old["工作台/serve.py"])

    def test_local_edit_after_install(self):
        tx = self.apply()["backup"]
        (self.root / "工作台/serve.py").write_bytes(b"keep")
        with self.assertRaisesRegex(u.Stop, "又修改"):
            u.operation(self.root, "rollback", tx)

    def test_signed_distribution(self):
        # The checkout itself is signed by the publisher, not the ephemeral fixture key.
        self.doCleanups()
        release = u.verify(u.read(HERE / u.INDEX))
        self.assertEqual(u.actual(HERE, release["files"]), release["files"])
        self.assertEqual(release["version"], u.VERSION)


class ReadinessTests(unittest.TestCase):
    def test_macos_scan_requires_process_list_and_cwd(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(u.sys, "platform", "darwin"), \
             patch.object(u.subprocess, "check_output") as ps, patch.object(u.subprocess, "run") as lsof:
            root = Path(tmp).resolve()
            ps.return_value = b""
            with self.assertRaisesRegex(u.Stop, "无法核实"):
                u.busy(root)
            ps.return_value = f"{os.getpid()} python\n666 python serve.py --port 1234".encode()
            lsof.return_value = u.subprocess.CompletedProcess([], 1, stdout=b"")
            with self.assertRaisesRegex(u.Stop, "无法核实"):
                u.busy(root)
            lsof.return_value = u.subprocess.CompletedProcess([], 0, stdout=f"n{root}".encode())
            if os.name != "nt":
                with self.assertRaisesRegex(u.Stop, "尚未退出"):
                    u.busy(root)
            lsof.return_value = u.subprocess.CompletedProcess([], 0, stdout=b"n/another-install")
            u.busy(root)

    def test_project_python_requires_functional_verifier(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PYTHON": ""}):
            root = Path(tmp).resolve() / "Example Space"
            env = root / ".venv"
            exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            exe.parent.mkdir(parents=True)
            exe.touch(mode=0o755)
            self.assertIsNone(u.project_python(root))
            (env / "pyvenv.cfg").touch()
            with patch.object(u.subprocess, "run") as probe:
                probe.return_value.returncode = 1
                self.assertIsNone(u.project_python(root))
                probe.return_value.returncode = 0
                self.assertEqual(u.project_python(root), exe)
                with patch.object(u.sys, "prefix", str(env)):
                    self.assertIsNone(u.project_python(root))
                with patch.dict(os.environ, {"PYTHON":"custom"}), patch.object(u, "verifier_ready", return_value=True):
                    self.assertIsNone(u.project_python(root))
            with patch.object(u.os, "execv") as restart:
                u.use_project_python(root)
                restart.assert_not_called()


@unittest.skipUnless(os.getenv("VOC_TEST_OLD"), "CI uses a separate old checkout")
class RealUpgrade(unittest.TestCase):
    def test_public_migration(self):
        root = Path(os.environ["VOC_TEST_OLD"]).resolve()
        self.assertTrue((root / ".git").is_dir() and (root / "lines.json").is_file())
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve() / "原有安装"
            shutil.copytree(root, dest, symlinks=True)
            original = json.loads((dest / "lines.json").read_bytes())
            original["lines"][0]["name"] = "保留原来的品线名"
            (dest / "lines.json").write_bytes(u.encode(original))
            (dest / ".env").write_bytes(b"LOCAL=demo")
            # Some Windows Git installations expose directory links as file reparse points.
            # Verify the links themselves, never traverse their targets to take a data snapshot.
            def snapshot():
                out = {}
                for directory, dirs, files in os.walk(dest, followlinks=False):
                    if ".git" in dirs:
                        dirs.remove(".git")
                    if Path(directory) == dest and "runs" in dirs:
                        dirs.remove("runs")
                    for name in dirs + files:
                        path = Path(directory) / name
                        rel = path.relative_to(dest).as_posix()
                        if path.is_symlink():
                            out[rel] = os.readlink(path)
                        elif name in files and rel != u.INDEX and not u.managed(rel):
                            out[rel] = u.sha(path.read_bytes())
                return out
            before = snapshot()
            # Recreate a fixture archive from the checkout with canonical LF endings.
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
            env = u.read(HERE / u.INDEX)
            doc = copy.deepcopy(u.verify(env))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
                for n in doc["files"]:
                    z.writestr(n, (HERE / n).read_bytes().replace(b"\r\n", b"\n"))
            doc["zip_sha256"] = u.sha(buf.getvalue())
            key = Ed25519PrivateKey.generate()
            env = u.encode({"release": doc, "signature": key.sign(u.encode(doc)).hex()})
            with patch.object(u, "PUBLIC_KEY", key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()), \
                 patch.object(u, "latest", return_value=(doc["version"], {})), \
                 patch.object(u, "asset", side_effect=lambda v,n,m: env if n == u.INDEX else buf.getvalue()):
                offer = u.check(dest)
                self.assertFalse(offer["conflicts"])
                result = u.operation(dest, "apply", offer["approval"])
                self.assertEqual(result["result"], "updated")
                self.assertEqual(snapshot(), before)
                u.operation(dest, "rollback", result["backup"])
                self.assertFalse((dest / u.INDEX).exists())
                self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
