"""离线测试，拦截发往联通的 HTTP 请求。"""
import base64
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import requests
from Crypto.Cipher import PKCS1_v1_5
from Crypto.PublicKey import RSA

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import unicom_token as token


MOBILE = "18600000000"


class SmsTests(unittest.TestCase):
    def setUp(self):
        adapter = patch.object(requests.adapters.HTTPAdapter, "send")
        self.http = adapter.start()
        self.addCleanup(adapter.stop)

    def reply(self, body, status=200):
        response = requests.Response()
        response.status_code = status
        response._content = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.http.return_value = response

    def cli_send(self):
        output = io.StringIO()
        with patch.object(sys, "argv", ["unicom_token.py", "send", MOBILE]), redirect_stdout(output):
            rc = token.main()
        return rc, output.getvalue()

    def test_generic_reply_does_not_confirm_delivery(self):
        for code in ("0000", "0", 0):
            with self.subTest(code=code):
                self.reply({"rsp_code": code, "rsp_desc": "验证码已发送"})
                rc, message = self.cli_send()
                self.assertEqual(rc, 0)
                self.assertIn("无法确认", message)
                self.assertIn(str(code), message)
                self.assertNotIn("已发送", message)
                self.assertNotIn(MOBILE, message)

    def test_http_error_overrides_success_body(self):
        self.reply({"rsp_code": "0000", "rsp_desc": "验证码已发送"}, 503)
        rc, message = self.cli_send()
        self.assertNotEqual(rc, 0)
        self.assertIn("503", message)
        self.assertNotIn("已发送", message)

    def test_rejection_shows_provider_reason_and_code(self):
        self.reply({"rsp_code": "1234", "msg": "请稍后再试"})
        rc, message = self.cli_send()
        self.assertNotEqual(rc, 0)
        self.assertIn("1234", message)
        self.assertIn("请稍后再试", message)

    def test_mobile_rejection_takes_precedence_over_generic_code(self):
        self.reply({"code": "0", "rsp_code": "0001", "rsp_desc": "请输入正确的手机号码"})
        result = token.request_sms(MOBILE)
        self.assertFalse(result["ok"])
        self.assertIn("0001", result["desc"])
        self.assertIn("请输入正确的手机号码", result["desc"])

    def test_verification_required_is_not_a_submission(self):
        self.reply({"code": "ECS99998", "rsp_code": "0000", "dsc": "需要安全验证"})
        result = token.request_sms(MOBILE)
        self.assertFalse(result["ok"])
        self.assertIn("ECS99998", result["desc"])
        self.assertIn("中国联通 App", result["desc"])

    def test_code_only_acknowledgement_is_unconfirmed(self):
        self.reply({"code": 0})
        self.assertEqual(token.request_sms(MOBILE)["status"], "unconfirmed")

    def test_timeout_stops_after_one_request(self):
        self.http.side_effect = requests.Timeout("private")
        rc, message = self.cli_send()
        self.assertNotEqual(rc, 0)
        self.assertIn("超时", message)
        self.assertNotIn("private", message)
        self.assertEqual(self.http.call_count, 1)

    def test_unexpected_replies_are_not_printed_as_success(self):
        for body in (b"<html>private</html>", [], None, {}):
            with self.subTest(body=body):
                self.reply(body)
                rc, message = self.cli_send()
                self.assertNotEqual(rc, 0)
                self.assertNotIn("private", message)

    def test_send_uses_same_device_as_login_without_random_appid(self):
        self.reply({"rsp_code": "0000"})
        with patch.object(token, "DEVICE_ID_OVERRIDE", "test-device"):
            token.send_code(MOBILE)
            sent = parse_qs(self.http.call_args.args[0].body)
            self.reply({"code": "4", "dsc": "验证码错误"})
            token.login(MOBILE, "123456")
            login = parse_qs(self.http.call_args.args[0].body)
        for key in ("deviceId", "deviceCode"):
            self.assertEqual(sent.get(key), ["test-device"])
            self.assertEqual(sent[key], login[key])
        self.assertNotIn("appId", sent)

    def test_sms_fields_round_trip_using_a_local_test_key(self):
        key = RSA.generate(1024)
        with patch.object(token, "LOGIN_PUBLIC_KEY", key.public_key(), create=True):
            self.reply({"rsp_code": "0000"})
            token.send_code(MOBILE)
            sent = parse_qs(self.http.call_args.args[0].body)
            self.reply({"code": "4"})
            token.login(MOBILE, "012345")
            login = parse_qs(self.http.call_args.args[0].body)
        self.assertNotEqual(sent["mobile"], login["mobile"])
        for field, expected in ((sent["mobile"], MOBILE), (login["mobile"], MOBILE),
                                (login["password"], "012345")):
            ciphertext = base64.b64decode(field[0], validate=True)
            self.assertEqual(PKCS1_v1_5.new(key).decrypt(ciphertext, None), expected.encode())


if __name__ == "__main__":
    unittest.main()
