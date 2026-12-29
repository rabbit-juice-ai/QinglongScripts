"""联通日常任务的离线回归用例，不读取真实账号或访问外网。"""
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

import requests


SCRIPT = Path(__file__).resolve().parents[1] / "tasks/china-unicom-grab/chinaUnicom_100_10.py"


def load_script(**env):
    spec = importlib.util.spec_from_file_location("unicom_daily", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, env, clear=True):
        spec.loader.exec_module(module)
    return module


daily = load_script()


class OfflineCase(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {}, clear=True))
        self.output = self.stack.enter_context(redirect_stdout(io.StringIO()))
        self.stack.enter_context(patch.object(daily.time, "sleep"))
        self.calls = []
        self.replies = {}
        self.stack.enter_context(patch.object(requests.adapters.HTTPAdapter, "send", self.send))
        self.user = daily.UserService(1, "dummy-token#dummy-app")
        self.stack.callback(self.user.session.close)
        self.user.ecs_token = "dummy-ecs"

    def send(self, request, **kwargs):
        self.calls.append(request)
        endpoint = urlsplit(request.url).path.rsplit("/", 1)[-1]
        reply = self.replies.get(endpoint, {})
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        response.status_code = 200
        if isinstance(reply, tuple):
            response.status_code, headers, reply = reply
            response.headers.update(headers)
        response.url = request.url
        response.request = request
        response._content = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        return response

    @property
    def endpoints(self):
        return [urlsplit(r.url).path.rsplit("/", 1)[-1] for r in self.calls]

    def stub(self, name, value=None):
        return self.stack.enter_context(patch.object(self.user, name, return_value=value))


def task(name, code="task", state="未完成"):
    return {"taskName": name, "taskCode": code, "finishText": state,
            "finishCount": 0 if state == "未完成" else 1, "needCount": 1}


class SafeTasks(OfflineCase):
    def setUp(self):
        super().setUp()
        self.user.sec_ticket = "dummy-ticket"
        self.user.sec_token = "dummy-sec"
        self.stub("get_secret_key_sec", b"offline")
        self.user.cloudDisk = SimpleNamespace(userToken="dummy-cloud")
        self.user.init_cloud_urls()

    def test_security_only_sign_weekly_and_explicitly_pending_rewards(self):
        names = ["添加黑名单", "号码标记", "同步通讯录", "骚扰拦截设置", "设置号段拦截", "新增亲情守护成员"]
        tasks = [task("联通助理-" + name) for name in names]
        tasks += [task("联通助理-查看周报", "weekly"), task("联通助理-签到1", "sign")]
        self.replies.update({
            "taskDetail": {"data": {"taskDetail": {"taskList": tasks}}},
            "toFinish": {"code": "0000"},
            "sign": {"code": "0000", "msg": "签到任务为联通助理/联通安全管家付费用户成长体系，快来加入"},
        })
        self.user.executeAllTasks_sec()
        started = [json.loads(r.body)["taskCode"] for r in self.calls if r.url.endswith("/toFinish")]
        self.assertEqual(started, ["weekly"])
        self.assertEqual(self.endpoints.count("sign"), 1)
        self.assertNotIn("receive", self.endpoints)
        self.assertIn("付费", self.output.getvalue())
        self.assertNotIn("完成签到", self.output.getvalue())
        self.assertFalse(self.user.notify_logs)

    def test_security_claims_only_a_known_pending_task(self):
        tasks = [task("联通助理-查看周报", "weekly", "待领取"),
                 task("联通助理-号码标记", "unsafe", "待领取")]
        self.replies["taskDetail"] = {"data": {"taskDetail": {"taskList": tasks}}}
        self.replies["receive"] = {"code": "0000", "data": {"score": 2}}
        self.user.executeAllTasks_sec()
        self.assertEqual(self.endpoints, ["taskDetail", "receive"])
        self.assertEqual(json.loads(self.calls[-1].body), {"taskCode": "weekly"})

    def test_empty_cloud_has_no_automatic_cleanup_or_expired_lottery(self):
        for name in ("getTicketByNative_cloud", "get_ltypDispatcher_cloud", "get_city_info",
                     "get_userInfo_cloud", "init_cloud_task_records_state", "get_secret_key_cloud"):
            self.stub(name, True)
        self.stub("query_cloud_task_list_cloud", [])
        draw = self.stub("draw_lottery_cloud")
        with patch.object(self.user, "clean_duplicate_files_cloud", create=True) as cleanup:
            self.user.ltyp_task()
            cleanup.assert_not_called()
        draw.assert_not_called()
        self.assertEqual(self.calls, [])
        self.assertIn("任务列表为空", self.output.getvalue())
        self.assertNotIn("batchClean", self.user.cloudDiskUrls)

    def test_cloud_does_not_prepare_upload_or_report_unknown_backup(self):
        tasks = [task("当月上传容量满1GB"), task("微信备份"), task("新照片自动备份"),
                 task("未知任务"), task("每日签到", "sign")]
        self.stub("query_cloud_task_list_cloud", tasks)
        upload = self.stub("get_cloud_upload_file_path")
        start = self.stub("toFinish_cloud")
        sign = self.stub("dosign_cloud")
        self.user.get_taskDetail_cloud()
        upload.assert_not_called()
        start.assert_called_once_with("sign", "每日签到", False)
        sign.assert_called_once_with("sign", "每日签到")
        self.assertFalse(self.calls)

    def test_cloud_custom_file_alone_does_not_enable_upload(self):
        os.environ["UNICOM_CLOUD_UPLOAD_FILE"] = str(SCRIPT)
        self.assertIsNone(self.user.get_cloud_upload_file_path())
        self.assertFalse(self.user.doUpload_cloud("upload", "上传"))
        self.assertFalse(self.user.do_activity_upload_cloud("test"))
        self.assertFalse(self.calls)

    def test_upload_switch_alone_never_creates_a_file_or_enrols(self):
        os.environ.update(UNICOM_CLOUD_UPLOAD_ENABLE="1", UNICOM_CLOUD_LOTTERY_ACTIVITY_ID="custom")
        self.replies["lottery-times"] = {"meta": {"code": "90003603"}}
        self.assertIsNone(self.user.get_cloud_upload_file_path())
        self.user.draw_lottery_cloud()
        self.assertEqual(self.endpoints, ["lottery-times"])

    def test_explicit_upload_no_replay_on_timeout_or_non_json_success(self):
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        file = Path(tmp) / "example.jpg"
        file.write_bytes(b"offline test data")
        os.environ.update(UNICOM_CLOUD_UPLOAD_ENABLE="true", UNICOM_CLOUD_UPLOAD_FILE=str(file))
        for result in (requests.Timeout("timed out"), b"bad", {"meta": {"code": "9999"}}):
            with self.subTest(result=result):
                self.replies["upload2C"] = result
                self.calls.clear()
                self.assertFalse(self.user.doUpload_cloud("upload", "上传"))
                self.assertEqual(self.endpoints, ["upload2C"])
                self.assertNotIn("上传成功", self.output.getvalue())

    def test_activity_never_auto_opens_even_with_file_upload_enabled(self):
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        file = Path(tmp) / "example.jpg"
        file.write_bytes(b"offline image")
        os.environ.update(UNICOM_CLOUD_UPLOAD_ENABLE="true", UNICOM_CLOUD_UPLOAD_FILE=str(file),
                          UNICOM_CLOUD_LOTTERY_ACTIVITY_ID="custom")
        self.user.city_info = [{"proCode": "01", "proName": "测试"}]
        self.replies["lottery-times"] = {"meta": {"code": "90003603"}}
        self.replies["checkActivityStatus"] = {"meta": {"code": "200"}, "result": {"state": "0"}}
        self.user.draw_lottery_cloud()
        self.assertEqual(self.endpoints, ["lottery-times", "checkActivityStatus"])

    def test_cloud_lottery_does_not_enrol_or_upload_to_gain_chances(self):
        os.environ["UNICOM_CLOUD_LOTTERY_ACTIVITY_ID"] = "custom"
        self.replies["lottery-times"] = {"meta": {"code": "90003603"}}
        self.user.draw_lottery_cloud()
        self.assertEqual(self.endpoints, ["lottery-times"])

    def test_cloud_rejection_is_distinct_from_valid_empty_tasks(self):
        self.user.cloudDisk.userticket = "dummy-ticket"
        self.stub("get_userticket_cloud", True)
        self.replies["taskDetail"] = {"code": "9999", "data": None}
        self.user.get_taskDetail_cloud()
        self.assertIn("9999", self.output.getvalue())
        self.assertNotIn("任务列表为空", self.output.getvalue())

    def test_expired_cloud_lottery_stops_without_upload(self):
        os.environ["UNICOM_CLOUD_LOTTERY_ACTIVITY_ID"] = "old"
        self.replies["lottery-times"] = {"meta": {"code": "90003601"}}
        self.user.draw_lottery_cloud()
        self.assertEqual(self.endpoints, ["lottery-times"])
        self.assertIn("已过期", self.output.getvalue())

    def test_paid_message_or_automatic_award_does_not_trigger_redundant_claim(self):
        self.replies["sign"] = {"code": "0000", "data": {"score": 1}}
        self.replies["taskDetail"] = {"data": {"taskDetail": {"taskList": [task("联通助理-签到1")]}}}
        self.user.executeAllTasks_sec()
        self.assertEqual(self.endpoints, ["taskDetail", "sign"])
        self.assertIn("1 积分", self.output.getvalue())


class DailyResults(OfflineCase):
    def test_missing_sign_state_or_amount_is_not_treated_as_no_sign_or_zero(self):
        self.replies["getContinuous"] = {"code": "0000", "data": {}}
        self.replies["getTelephone"] = {"status": "0000", "data": {"month": "12"}}
        self.user.sign_getContinuous()
        self.user.sign_getTelephone(is_initial=True)
        self.assertNotIn("daySign", self.endpoints)
        self.assertNotIn("0.00元", self.output.getvalue())
        self.assertFalse(hasattr(self.user, "sign_initial_amount"))

    def test_redemption_heading_only_counts_actual_redemption_records(self):
        self.replies["phoneDetails"] = {"status": "0000", "data": {"detailedBO": [
            {"remark": "签到", "booksNumber": 1}, {"remark": "兑换话费券", "booksNumber": 10}]}}
        self.user.sign_query_my_prizes()
        self.assertIn("最近 1 条", self.output.getvalue())
        self.assertNotIn("最近 5 条", self.output.getvalue())

    def test_cash_bounded_on_missing_ticket(self):
        ticket = self.stub("openPlatLineNew")
        self.user.ttlxj_task()
        self.assertLessEqual(ticket.call_count, 3)
        self.assertFalse(self.calls)

    def test_repeated_cash_authorization_request_stops_without_reauth_loop(self):
        self.stub("openPlatLineNew", {"ticket": "dummy", "type": "02", "loc": "dummy"})
        self.replies["check"] = lambda _: {
            "code": "2101000100", "data": {"woauth_login_url": "https://epay.10010.com/login?url="}
        } if self.endpoints.count("check") < 4 else {"code": "9999"}
        self.replies["login"] = (302, {"Location": "https://epay.10010.com/?rptid=dummy"}, {})
        self.user.ttlxj_task()
        self.assertEqual(self.endpoints, ["authorize", "check", "login", "check"])

    def test_unreadable_cash_reply_never_repeats_draw(self):
        self.stub("openPlatLineNew", {"ticket": "dummy", "type": "test", "loc": "dummy"})
        self.stub("ttlxj_authorize", True)
        self.stub("ttlxj_auth_check", True)
        self.replies.update({
            "userDrawInfo": {"code": "0000", "data": {"dayOfWeek": 2, "day2": "1"}},
            "unifyDrawNew": b"not json",
            "queryAvailable": {"code": "0000", "data": {"availableAmount": "0"}},
        })
        self.user.ttlxj_task()
        self.assertEqual(self.endpoints, ["userDrawInfo", "unifyDrawNew", "queryAvailable"])
        self.assertIn("未确认", self.output.getvalue())
        self.assertIn("0.00元", self.output.getvalue())

    def test_cash_inner_failure_overrides_outer_success(self):
        self.replies["unifyDrawNew"] = {
            "code": "0000", "data": {"returnCode": "9", "returnMsg": "活动已结束", "prizeName": "红包"}}
        self.user.ttlxj_unifyDrawNew("B")
        self.assertIn("活动已结束", self.output.getvalue())
        self.assertNotIn("成功", self.output.getvalue())

    def test_cash_accepts_award_template_and_named_prize(self):
        for data in [{"returnCode": 0, "awardTipContent": "获得xx元立减金", "amount": "0.08"},
                     {"prizeName": "0.08元立减金"}]:
            with self.subTest(data=data):
                self.replies["unifyDrawNew"] = {"code": "0000", "data": data}
                self.user.ttlxj_unifyDrawNew("B")
                self.assertIn("0.08元立减金", self.user.notify_logs[-1])

    def test_cash_unknown_is_not_reported_as_success_zero_or_signed(self):
        self.replies.update({key: {"code": "0000", "data": {}} for key in
                             ("unifyDrawNew", "userDrawInfo", "queryAvailable")})
        self.user.ttlxj_do_tasks()
        self.user.ttlxj_unifyDrawNew("B")
        self.user.ttlxj_query_available()
        output = self.output.getvalue()
        self.assertNotIn("成功", output)
        self.assertNotIn("已打卡", output)
        self.assertNotIn("0.00元", output)
        self.assertIn("未确认", output)

    def test_market_skips_retired_features_and_queries_once(self):
        self.stub("market_get_ticket", "ticket")
        self.stub("market_get_user_token", "market")
        self.stub("market_get_all_tasks", [])
        self.stub("market_get_raffle", False)
        water = self.stub("market_watering_task")
        status = self.stub("query_market_watering_status")
        member = self.stub("market_member_center_task")
        self.replies["queryReceiveRecord"] = {"code": 200, "data": {"recordObjs": [
            {"receiveTime": datetime.now().strftime("%Y-%m-%d"), "recordName": "10元话费充值券"},
            {"receiveTime": "2020-12-01", "recordName": "5元话费充值券"},
        ]}}
        for query_only in (False, True):
            self.calls.clear()
            self.user.market_task(query_only)
            water.assert_not_called()
            status.assert_not_called()
            member.assert_not_called()
            self.assertEqual(self.endpoints, ["queryReceiveRecord"])
            self.assertIn("10.00元", self.output.getvalue())
            self.assertIn("5元话费充值券", self.output.getvalue())
            self.assertNotIn("自动领奖已开启", self.output.getvalue())

    def test_market_differentiates_missing_result_from_explicit_loss(self):
        for data, expected in [({}, "未确认"), (None, "未确认"), ({"isWinning": False}, "未中奖"),
                               ({"isWinning": "0", "prizesName": "红包"}, "未中奖"),
                               ({"prizesName": "谢谢参与"}, "未中奖"),
                               ({"isWinning": True, "prizesName": "日包"}, "日包")]:
            with self.subTest(data=data):
                self.replies["userRaffle"] = {"code": 200, "msg": "操作成功", "data": data}
                self.user.market_user_raffle("market")
                last = self.output.getvalue().splitlines()[-1]
                self.assertIn(expected, last)
                if expected != "日包":
                    self.assertNotIn("抽奖成功", last)


class ServiceAccess(OfflineCase):
    def setUp(self):
        super().setUp()
        self.user.account_mobile = "10000000000"
        self.replies.update({
            "getTicketByNative": {"rsp_code": "0000", "ticket": "dummy-ticket"},
            "getTokenByTicket": {"code": "200", "data": "dummy-cloud-token"},
            "login": {"code": 200, "data": {"user_token": "dummy-sign-token"}},
            "sign": {"code": 200, "data": {"score": 5}},
        })

    def test_wostore_sign_uses_ticket_without_old_redirect_or_lottery(self):
        self.user.wostore_cloud_task()
        self.assertEqual(self.endpoints, ["getTicketByNative", "getTokenByTicket", "login", "sign"])
        self.assertEqual(json.loads(self.calls[1].body)["ticket"], "dummy-ticket")
        self.assertEqual(json.loads(self.calls[2].body)["code"], "dummy-cloud-token")
        self.assertEqual(json.loads(self.calls[2].body)["activityId"], "Points_Sign_2507")
        self.assertEqual(self.calls[3].headers.get("X-USR-TOKEN"), "dummy-sign-token")
        self.assertIn("签到成功", self.output.getvalue())
        self.assertNotIn("dummy-", self.output.getvalue())
        for req in self.calls[1:]:
            self.assertNotIn("token_online", req.headers.get("Cookie", ""))

    def test_wostore_stops_on_missing_activity_token_and_hides_redirect(self):
        self.replies["login"] = {"code": 200, "data": {"url": "https://example.org/?token=dummy-secret"}}
        self.user.wostore_cloud_task()
        self.assertEqual(self.endpoints, ["getTicketByNative", "getTokenByTicket", "login"])
        self.assertNotIn("dummy-", self.output.getvalue())
        self.assertNotIn("签到成功", self.output.getvalue())

    def test_wostore_stops_at_business_rejection(self):
        self.replies["getTokenByTicket"] = {"code": 403, "msg": "需签署协议", "data": "dummy-secret"}
        self.user.wostore_cloud_task()
        self.assertEqual(self.endpoints, ["getTicketByNative", "getTokenByTicket"])
        self.assertIn("403", self.output.getvalue())
        self.assertNotIn("dummy-", self.output.getvalue())

    def test_main_cookies_are_scoped_and_explicit_headers_preserved(self):
        self.user.request("GET", "https://act.10010.com/path")
        self.user.request("GET", "https://10010.com.example.org/path")
        self.user.request("GET", "http://act.10010.com/path")
        self.user.request("GET", "https://act.10010.com/path", headers={"Cookie": "only=business"})
        self.assertIn("token_online=dummy-token", self.calls[0].headers["Cookie"])
        for req in self.calls[1:3]:
            self.assertNotIn("dummy-", req.headers.get("Cookie", ""))
        self.assertEqual(self.calls[-1].headers["Cookie"], "only=business")

    def test_credentials_and_sensitive_links_stay_out_of_logs_and_notifications(self):
        self.user.account_mobile = "10000000000"
        self.user.log("账号 10000000000 dummy-token dummy-app dummy-ecs "
                      "https://example.org/?ticket=private-value "
                      "{'secretKey': 'private-value', 'token': 'private-value'}", notify=True)
        for output in (self.output.getvalue(), self.user.notify_logs[0]):
            for secret in ("dummy-", "private-value", "10000000000"):
                self.assertNotIn(secret, output)
        self.assertTrue(self.user.session.verify)


class AitingPoints(OfflineCase):
    def setUp(self):
        super().setUp()
        # 模拟仅配置了工具条目且主登录返回了加密号码。
        self.user.account_mobile = "10000000000"
        self.user.woread_accesstoken = "dummy-access"
        self.replies.update({
            "login": {"code": "0000", "data": {"token": "dummy-read", "verifycode": "dummy-v",
                                               "userid": "offline", "userindex": "1"}},
            "getPointCenterTicket": {
                "code": "0000", "data": "https://m.jf.10010.com/index.html?ticket=dummy%2Bticket"},
            "getSecretKey": {"code": "0000", "data": {"secretKey": "dummy-key"}},
            "taskDetail": {"code": "0000", "data": {"taskDetail": {"taskList": [
                task("每日签到", "sign-test"), task("开启消息通知", "unsafe"),
                task("邀请好友", "invite"), task("阅读", "read"),
            ]}}},
            "userInfo": {"code": "0000", "data": {"availableScore": 11, "todayEarnScore": 1}},
            "sign": {"code": "0000", "data": {"score": 1}},
        })

    def test_point_center_only_signs_real_list_task(self):
        self.user.aiting_task()
        self.assertEqual(self.endpoints, ["login", "getPointCenterTicket", "getSecretKey",
                                          "taskDetail", "sign", "userInfo"])
        self.assertEqual(json.loads(self.calls[-2].body), {"taskCode": "sign-test"})
        self.assertEqual(self.calls[-2].headers["ticket"], "dummy+ticket")
        self.assertIn("签到", self.output.getvalue())
        self.assertNotIn("dummy", self.output.getvalue())
        self.assertNotIn(self.user.account_mobile, self.output.getvalue())

    def test_unauthenticated_points_does_not_change_main_login_or_log_response(self):
        self.user.valid = True
        self.replies["getPointCenterTicket"] = {
            "code": "9999", "message": "用户未登录", "data": "dummy-secret"}
        self.user.aiting_task()
        self.assertIn("9999", self.output.getvalue())
        self.assertNotIn("dummy", self.output.getvalue())
        self.assertTrue(self.user.valid)
        self.assertEqual(self.endpoints, ["login", "getPointCenterTicket"])

    def test_no_phone_no_placeholder_or_outbound_requests(self):
        self.user.account_mobile = ""
        self.user.aiting_task()
        self.assertFalse(self.calls)

    def test_no_action_in_query_mode(self):
        self.user.aiting_task(is_query_only=True)
        self.assertEqual(self.endpoints, ["login", "getPointCenterTicket", "getSecretKey", "userInfo"])

    def test_empty_task_list_does_not_claim_all_completed(self):
        self.replies["taskDetail"] = {"code": "0000", "data": {"taskDetail": {"taskList": []}}}
        self.user.aiting_task()
        self.assertNotIn("sign", self.endpoints)
        self.assertNotIn("所有任务已完成", self.output.getvalue())
        self.assertIn("userInfo", self.endpoints)


class CouponSafety(OfflineCase):
    def setUp(self):
        super().setUp()
        self.candidate = {"id": "fake", "typeCode": "0"}
        self.replies["prizeConvert"] = {"status": "0000", "data": {"uuid": "dummy-order"}}
        self.replies["prizeConvertResult"] = {"status": "0000", "data": {"errorCode": "0"}}

    def enable(self):
        self.stack.enter_context(patch.object(daily, "GRAB_ENABLED", True))
        self.stack.enter_context(patch.object(daily, "GRAB_RETRY_TIMES", 3))

    def test_grab_disabled_by_default_or_env_but_available_on_request(self):
        self.assertFalse(daily.GRAB_ENABLED)
        self.assertFalse(load_script(UNICOM_GRAB_ENABLE="false").GRAB_ENABLED)
        self.assertTrue(load_script(UNICOM_GRAB_ENABLE="true").GRAB_ENABLED)
        self.user.sign_grabCoupon()
        self.user.sign_grab_execute(self.candidate)
        self.assertFalse(self.calls)

    def test_unknown_result_never_replays_convert(self):
        self.enable()
        for result in (requests.Timeout("timed out"), b"bad", {}, {"status": "0000", "data": None}):
            with self.subTest(result=result):
                self.calls.clear()
                self.user.notify_logs.clear()
                self.replies["prizeConvertResult"] = result
                self.user.sign_grab_execute(self.candidate)
                self.assertEqual(self.endpoints, ["prizeConvert", "prizeConvertResult"])
                self.assertIn("核对", "".join(self.user.notify_logs))
                self.assertNotIn("抢兑成功", "".join(self.user.notify_logs))

    def test_submit_timeout_does_not_trigger_proxy_replay(self):
        self.enable()
        os.environ["UNICOM_PROXY_API"] = "https://example.invalid"
        proxy = self.stub("failover_proxy")
        self.replies["prizeConvert"] = requests.Timeout("timed out")
        self.user.sign_grab_execute(self.candidate)
        self.assertEqual(self.endpoints, ["prizeConvert"])
        proxy.assert_not_called()

    def test_inner_limit_overrides_success_and_stops(self):
        self.enable()
        self.replies["prizeConvertResult"] = {"status": "0000", "data": {"errorCode": 10013}}
        self.user.sign_grab_execute(self.candidate)
        self.assertEqual(self.endpoints, ["prizeConvert", "prizeConvertResult"])
        self.assertNotIn("抢兑成功", self.output.getvalue())
        self.assertIn("10013", "".join(self.user.notify_logs))

    def test_unconfirmed_processing_response_is_not_a_success(self):
        self.enable()
        self.replies["prizeConvertResult"] = {"status": "0000", "data": {"message": "处理中"}}
        self.user.sign_grab_execute(self.candidate)
        self.assertEqual(self.endpoints, ["prizeConvert", "prizeConvertResult"])
        self.assertIn("核对", "".join(self.user.notify_logs))
        self.assertNotIn("抢兑成功", self.output.getvalue())

    def test_explicit_temporary_rejection_may_retry_before_order(self):
        self.enable()
        self.replies["prizeConvert"] = lambda _: (
            {"status": "0053"} if self.endpoints.count("prizeConvert") == 1
            else {"status": "0000", "data": {"uuid": "dummy-order"}})
        self.user.sign_grab_execute(self.candidate)
        self.assertEqual(self.endpoints, ["prizeConvert", "prizeConvert", "prizeConvertResult"])
        self.assertIn("抢兑成功", "".join(self.user.notify_logs))

    def test_success_requires_confirmation_and_hides_order_number(self):
        self.enable()
        os.environ["UNICOM_GRAB_DEBUG"] = "true"
        self.user.sign_grab_execute(self.candidate)
        self.assertEqual(self.endpoints, ["prizeConvert", "prizeConvertResult"])
        self.assertIn("抢兑成功", "".join(self.user.notify_logs))
        self.assertNotIn("dummy-order", self.output.getvalue())

    def test_submit_without_order_or_with_business_failure_is_not_retried(self):
        self.enable()
        for result in ({"status": "0000"}, {"status": "0000", "data": {"errorCode": "10013"}},
                       {"status": "0000", "data": {"uuid": "dummy-order", "errorCode": 10013}},
                       {"status": "10013"}, b"bad"):
            with self.subTest(result=result):
                self.calls.clear()
                self.replies["prizeConvert"] = result
                self.user.sign_grab_execute(self.candidate)
                self.assertEqual(self.endpoints, ["prizeConvert"])

    def test_invalid_times_stale_sessions_and_missing_id_do_not_submit(self):
        self.enable()
        clock = self.stack.enter_context(patch.object(daily, "datetime", wraps=datetime))
        clock.now.return_value = datetime(2026, 12, 29, 18, 0, 2)
        for when, product, allowed in [
            ("invalid", "id", False), ("10:00", "id", False), ("18:00", None, False),
            ("18:30:00", "id", False), ("18:00:00", "id", True),
            ("18:00", "id", True), ("2026-12-29 18:00:00", "id", True),
        ]:
            with self.subTest(when=when, product=product):
                self.calls.clear()
                item = {"product_name": "10元话费充值抵扣券", "product_id": product}
                tab = {"time": when, "timeLimitQuanListData": [item]}
                self.replies["prizeList"] = {"status": "0000", "data": {"datails": {"tabItems": [tab]}}}
                self.user.sign_grabCoupon()
                self.assertEqual(self.endpoints.count("prizeConvert"), int(allowed))


class DailyRun(OfflineCase):
    def setUp(self):
        super().setUp()
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.cache = Path(tmp) / "cache.json"
        self.stack.enter_context(patch.object(daily, "UNICOM_TOKEN_CACHE_PATH", str(self.cache)))
        self.push = self.stack.enter_context(patch.object(daily, "feishu_push", return_value=True))
        os.environ["chinaUnicomCookie"] = "dummy-first#dummy-app#10000000001&dummy-second##10000000002"
        amounts = iter(["12.31", "16.29", "17.41", "17.51"])
        self.replies.update({
            "onLine.htm": {"code": "0", "desmobile": "enc_mask", "ecs_token": "dummy-ecs"},
            "getTelephone": lambda _: {"status": "0000", "data": {"telephone": next(amounts)}},
            "getContinuous": lambda req: {"code": "0000", "data": {
                "todayIsSignIn": "n" if "dummy-first" in req.headers["Cookie"] else "y"}},
            "daySign": {"code": "0000", "data": {"statusDesc": "签到成功", "redSignMessage": "+3.88元"}},
            "taskList": {"code": "0000", "data": {"taskList": []}},
            "phoneDetails": {"status": "0000", "data": {"detailedBO": []}},
            "openPlatLineNew.htm": (302, {"Location": "https://example.org/?ticket=dummy-ticket&type=02"}, {}),
            "check": {"code": "0000", "data": {"authInfo": {}}},
            "userDrawInfo": {"code": "0000", "data": {"dayOfWeek": 2, "day2": "1"}},
            "unifyDrawNew": {"code": "0000", "data": {}},
            "queryAvailable": {"code": "0000", "data": {"availableAmount": 0}},
            "marketUnicomLogin": {"code": 200, "data": {"token": "dummy-market"}},
            "getTicketByNative": {"rsp_code": "9999", "code": "9999"},
        })

    def test_two_account_run_with_one_failed_service(self):
        # 业务模块异常应限制在当前模块内，不能丢掉第二个账号或通知。
        with patch.object(daily.UserService, "ltyp_task", side_effect=ValueError("dummy-secret")):
            daily.main()
        self.assertEqual(self.endpoints.count("onLine.htm"), 2)
        self.assertEqual(self.endpoints.count("daySign"), 1)
        self.assertEqual(self.endpoints.count("unifyDrawNew"), 2)
        self.assertEqual(self.endpoints.count("queryReceiveRecord"), 2)
        self.assertNotIn("prizeConvert", self.endpoints)
        self.assertEqual(self.output.getvalue().count("==== 沃云手机 ===="), 2)
        self.assertNotIn("dummy-", self.output.getvalue())
        self.push.assert_called_once()
        content = self.push.call_args.args[1]
        self.assertIn("增加 3.98元", content)
        self.assertIn("增加 0.10元", content)
        self.assertNotIn("1000000000", content)
        self.assertNotIn("dummy-", content)
        self.assertEqual(len(json.loads(self.cache.read_text())), 2)

    def test_query_mode_sends_no_task_actions(self):
        os.environ["UNICOM_TEST_MODE"] = "query"
        daily.main()
        self.assertEqual(self.endpoints.count("onLine.htm"), 2)
        self.assertEqual(self.endpoints.count("getTelephone"), 2)
        for endpoint in ("daySign", "completeTask", "prizeConvert", "unifyDrawNew", "userRaffle",
                         "sign", "toFinish", "receive", "openActivity", "upload2C", "batchClean"):
            self.assertNotIn(endpoint, self.endpoints)

    def test_two_accounts_use_independent_sessions_and_never_send_main_token_to_partners(self):
        daily.main()
        self.assertEqual(self.endpoints.count("onLine.htm"), 2)
        self.assertEqual(self.endpoints.count("daySign"), 1)
        self.assertNotIn("dummy-", self.output.getvalue())
        for request in self.calls:
            cookies = request.headers.get("Cookie", "")
            self.assertFalse("dummy-first" in cookies and "dummy-second" in cookies)
            if not urlsplit(request.url).hostname.endswith(".10010.com"):
                self.assertNotIn("token_online", cookies)


if __name__ == "__main__":
    unittest.main()
