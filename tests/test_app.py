from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import urlopen, Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import api
import web
import worker
import ymq


class Tests(unittest.TestCase):
    def test_signature(self):
        req = ymq.signed_request("ak", "sk", {"Action": "SendMessage", "MessageBody": "abc тест"},
                                 datetime(2026, 1, 1, tzinfo=timezone.utc))
        # Reference signature from botocore.auth.SigV4Auth
        self.assertTrue(req.get_header("Authorization").endswith(
            "85a77408ee6404a1f71ea352687615f7e8c78f87c10e210e330d882439614ed6"))

    def test_queue(self):
        xml = b"""<ReceiveMessageResponse xmlns="urn:queue"><ReceiveMessageResult>
        <Message><Body>payload</Body><ReceiptHandle>abc</ReceiptHandle>
        <Attribute><Name>ApproximateReceiveCount</Name><Value>2</Value></Attribute></Message>
        </ReceiveMessageResult></ReceiveMessageResponse>"""
        with patch("ymq.urlopen", return_value=BytesIO(xml)):
            self.assertEqual(ymq.Queue("url", "ak", "sk").receive(), ("payload", "abc", 2))

    def test_bad_task(self):
        for body in ("", "{}", '{"value":true}', '{"value":1,"seconds":101}'):
            res = api.handler({"httpMethod": "POST", "body": body}, None)
            self.assertEqual(res["statusCode"], 400)

    @patch.dict(os.environ, QUEUE_URL="test", ACCESS="ak", SECRET="sk")
    @patch("api.Queue.send", return_value="message")
    def test_submit(self, send):
        res = api.handler({"httpMethod": "POST", "body": '{"value":7}'}, None)
        self.assertEqual(res["statusCode"], 202)
        self.assertEqual(json.loads(send.call_args.args[0])["task_id"], json.loads(res["body"])["task_id"])

    def test_worker(self):
        queue = Mock()
        task = "a"*32
        job = (json.dumps(dict(task_id=task, value=9, seconds=12)), "receipt", 2)
        with patch("worker.time.sleep"), patch("worker.store") as store, patch("builtins.print"):
            store.side_effect = [None, OSError("storage unavailable")]
            with self.assertRaises(OSError):
                worker.process(queue, "w1", job)
            queue.delete.assert_not_called()
            store.side_effect = None
            worker.process(queue, "w2", job)
            path, result = store.call_args.args
            self.assertEqual(path, "results/" + task)
            self.assertEqual(result["result"], 81)
            self.assertEqual(result["worker_id"], "w2")
            queue.delete.assert_called_once_with("receipt")

    @patch.dict(os.environ, BUCKET="test")
    @patch("worker.auth", return_value={})
    def test_duplicate(self, auth):
        existing = BytesIO(b'{"task_id":"a","result":81,"worker_id":"w1"}')
        conflict = HTTPError("url", 412, "exists", {}, None)
        with patch("worker.urlopen", side_effect=[conflict, existing]) as http:
            worker.store("results/a", dict(task_id="a", result=81, worker_id="w2"))
            request = http.call_args_list[0].args[0]
            self.assertEqual(request.get_header("If-none-match"), "*")
            self.assertEqual(http.call_args.args[0].method if hasattr(http.call_args.args[0], "method")
                             else http.call_args.args[0].get_method(), "GET")

    def test_web(self):
        server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Web)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            self.assertEqual(urlopen(url + "/health").read().strip(), b"ok")
            self.assertTrue(urlopen(url + "/").read().startswith(b"Hello from "))
            with patch.dict(os.environ, FUNCTION_ID="test"), patch("web.forward", return_value=(202, b"{}")):
                self.assertEqual(urlopen(Request(url + "/tasks", b"{}")).status, 202)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
