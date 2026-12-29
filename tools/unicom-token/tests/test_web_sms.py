"""测试本地网页的发码流程，所有外部 HTTP 请求均由本地响应代替。"""
import http.client
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import unicom_token_web as web


CHALLENGE = {
    "code": "ECS99998", "type": "10", "mobile": "test-context",
    "url": "https://img.client.10010.com/loginRisk/index.html",
}


def response(body):
    result = requests.Response()
    result.status_code = 200
    result._content = json.dumps(body).encode()
    return result


class WebSmsTests(unittest.TestCase):
    def setUp(self):
        self.server = web.SmsServer(("127.0.0.1", 0), web.H)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        adapter = patch.object(requests.adapters.HTTPAdapter, "send")
        self.http = adapter.start()
        self.addCleanup(adapter.stop)

    def post(self, path="/api/send", **params):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            conn.request("POST", path, json.dumps(params), {"Content-Type": "application/json"})
            return json.load(conn.getresponse())
        finally:
            conn.close()

    def test_verified_request_continues_once_with_original_fields(self):
        self.http.side_effect = [response(CHALLENGE), response({"rsp_code": "0000"})]
        start = self.post(mobile="18600000000")
        self.assertEqual(start["status"], "verification")
        self.assertEqual(self.http.call_count, 1)
        self.assertNotIn("18600000000", json.dumps(start))
        self.assertEqual(start["context"], CHALLENGE)
        params = {"id": start["id"], "resultToken": "local-test-only"}
        result = self.post("/api/send/verify", **params)
        self.assertEqual(result["status"], "unconfirmed")
        first, second = [parse_qs(c.args[0].body) for c in self.http.call_args_list]
        self.assertEqual(second.pop("resultToken"), ["local-test-only"])
        self.assertEqual(first, second)
        self.assertFalse(self.post("/api/send/verify", **params)["ok"])
        self.assertEqual(self.http.call_count, 2)

    def test_rejects_unsupported_or_unsafe_challenge(self):
        for change in ({"type": "4"}, {"mobile": ""}, {"url": "https://example.org/"},
                       {"url": "https://img.client.10010.com/wrong-path"},
                       {"url": "https://img.client.10010.com@other.example/loginRisk/index.html"}):
            with self.subTest(change=change):
                self.http.return_value = response(dict(CHALLENGE, **change))
                result = self.post(mobile="18600000000")
                self.assertEqual(result["status"], "error")
                self.assertIn("中国联通 App", result["desc"])
                self.assertNotIn("context", result)

    def test_cancelled_verification_never_submits_again(self):
        self.http.return_value = response(CHALLENGE)
        start = self.post(mobile="18600000000")
        self.assertIn("id", start)
        for value in ("", "late-message"):
            result = self.post("/api/send/verify", id=start["id"], resultToken=value)
            self.assertFalse(result["ok"])
        self.assertEqual(self.http.call_count, 1)

    def test_expired_request_cannot_resume(self):
        self.http.return_value = response(CHALLENGE)
        with patch.object(web, "time") as clock:
            clock.monotonic.return_value = 100
            start = self.post(mobile="18600000000")
            clock.monotonic.return_value = 401
            result = self.post("/api/send/verify", id=start["id"], resultToken="local-test-only")
        self.assertFalse(result["ok"])
        self.assertEqual(self.http.call_count, 1)

    def test_cross_origin_post_is_blocked(self):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            conn.request("POST", "/api/send", '{"mobile":"18600000000"}',
                         {"Origin": "https://other.example"})
            self.assertEqual(conn.getresponse().status, 403)
        finally:
            conn.close()
        self.assertEqual(self.http.call_count, 0)

    def test_invalid_phone_is_rejected_locally(self):
        self.http.return_value = response({"rsp_code": "0000"})
        result = self.post(mobile="123")
        self.assertFalse(result["ok"])
        self.assertEqual(self.http.call_count, 0)
