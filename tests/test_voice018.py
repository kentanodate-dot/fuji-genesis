"""実況の音声は指定したローカル出力直下のPCMに限る。"""
from http.server import ThreadingHTTPServer
from http.client import HTTPConnection
from pathlib import Path
import tempfile
import threading
import unittest

from viewer.serve import make_handler


class Voice(unittest.TestCase):
    def test_pcm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            voice = root / "voice"
            voice.mkdir()
            (voice/"line000001.pcm").write_bytes(b"test")
            (voice/"line000002.pcm").symlink_to(voice/"line000001.pcm")
            for commentary in (None, root/"commentary.json"):
                handler = make_handler(root, commentary)
                with ThreadingHTTPServer(("127.0.0.1", 0), handler) as srv:
                    thread = threading.Thread(target=srv.serve_forever)
                    thread.start()
                    try:
                        conn = HTTPConnection(*srv.server_address, timeout=2)
                        for name in ("line000001.pcm", "line000002.pcm", "line000003.pcm",
                                     "../voice/line000001.pcm", "%2e%2e/voice/line000001.pcm", "other"):
                            conn.request("GET", "/voice/"+name)
                            response = conn.getresponse()
                            body = response.read()
                            if commentary and name=="line000001.pcm":
                                self.assertEqual((response.status,body), (200,b"test"))
                            else:
                                self.assertEqual(response.status,404)
                        conn.close()
                    finally:
                        srv.shutdown()
                        thread.join()
