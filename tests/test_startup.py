"""Focused tests for launching an enrolled public installation without opening a browser."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "工作台"))
import voc_update as u


class Launch(unittest.TestCase):
    @unittest.skipUnless(u.verifier_ready(), "signature verification requires cryptography")
    def test_official_asset_on_unavailable_metadata(self):
        signed = u.read(Path(__file__).resolve().parents[1] / u.INDEX)
        raw = u.encode(signed)
        with patch.object(u, "fetch", side_effect=[u.Stop("offline"), raw]) as requests:
            self.assertEqual(u.latest(), (u.VERSION, None))
            requests.assert_called_with("https://github.com/WaytoAIC/voc-workbench/releases/latest/download/voc-release.json", True)
        if os.name == "posix":
            import wayto_pair as w
            with patch.object(u, "fetch", side_effect=[u.Stop("offline"), raw]):
                self.assertEqual(w.upstream(w.VOC), signed)
            with patch.object(u, "fetch", side_effect=[u.Stop("offline"), raw]), self.assertRaises(w.f.InvalidSignature):
                w.upstream(w.SKILL)
        signed["release"]["version"] = "42.0.0"
        with patch.object(u, "fetch", side_effect=[u.Stop("offline"), u.encode(signed)]):
            with self.assertRaisesRegex(u.Stop, "签名"):
                u.latest()

    def test_port(self):
        for value in ("-1", "0", "65536", "word", "123\n", "127.0.0.1:123"):
            with patch.dict(os.environ, VOC2_PORT=value), self.assertRaises(u.Stop):
                u.startup_port()
        with patch.dict(os.environ, VOC2_PORT="52124"):
            self.assertEqual(u.startup_port(), 52124)

    def test_receipt(self):
        with tempfile.TemporaryDirectory() as tmp, patch("http.client.HTTPConnection") as client:
            root = Path(tmp)
            self.assertIsNone(u.running_instance(root, 52124))
            client.assert_not_called()
            u.save(u.state(root) / "live.json", {"session": "this-install", "port": 52124})
            response = client.return_value.getresponse.return_value
            response.status = 200
            body = dict(session="another", version=u.VERSION, token="private", pending=False, restarting=False)
            response.read.return_value = json.dumps(body).encode()
            with self.assertRaises(u.Stop):
                u.running_instance(root, 52124)
            body.update(session="this-install", restarting=True)
            response.read.return_value = json.dumps(body).encode()
            with self.assertRaises(u.Stop):
                u.running_instance(root, 52124)
            body.update(restarting=False)
            response.read.return_value = json.dumps(body).encode()
            seen = u.running_instance(root, 52124)
            self.assertNotIn("token", seen)
            self.assertNotIn("session", seen)
            self.assertEqual(seen["port"], 52124)

    @unittest.skipUnless(os.name == "posix", "Mac launcher")
    def test_duplicate_start_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "工作台"
            target.mkdir()
            (target / "serve.py").write_text("")
            with patch.object(u, "__file__", str(target / "voc_update.py")), \
                 patch.object(u, "current", return_value={"release": {"version": u.VERSION}}), \
                 patch.object(u, "status", return_value={"pending": False}), \
                 patch.object(u, "running_instance") as seen, patch("socket.socket") as sock, \
                 patch.object(u.subprocess, "Popen") as spawn:
                seen.return_value = {"version": u.VERSION}
                self.assertEqual(u.start_local(root)["result"], "running")
                spawn.assert_not_called()
                seen.return_value = None
                sock.return_value.__enter__.return_value.bind.side_effect = OSError()
                with self.assertRaises(u.Stop):
                    u.start_local(root)
                spawn.assert_not_called()
                sock.return_value.__enter__.return_value.bind.side_effect = None
                seen.side_effect = [None, {"version": u.VERSION}]
                spawn.return_value.poll.return_value = None
                self.assertEqual(u.start_local(root)["result"], "started")
                spawn.assert_called_once()
                self.assertEqual(spawn.call_args.kwargs["cwd"], root)


if __name__ == "__main__":
    unittest.main()
