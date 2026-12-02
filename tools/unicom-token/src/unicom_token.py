# -*- coding: utf-8 -*-
"""
联通 token 获取（本地版）
=========================

对应线上站 get-cookie.mxzu.net 的联通通道：
    手机号 + 验证码 + appId  ->  token

已实测的联通手厅接口：
    发码:  POST https://m.client.10010.com/mobileService/sendRadomNum.htm   (mobile)
    登录:  POST https://m.client.10010.com/mobileService/radomLogin.htm
           mobile + password(=验证码) + appId + 设备参数  ->  token_online

用法（命令行）：
    python unicom_token.py send  <手机号>                 # 发送短信验证码
    python unicom_token.py login <手机号> <验证码> [appId] # 用验证码换 token
    python unicom_token.py genappid                       # 随机生成一个 appId

环境变量（可选）：
    UNICOM_DEVICE_ID    强制指定设备ID（默认按手机号自动派生，每账号一个）
    UNICOM_VERSION      手厅版本号（默认 android@8.0902）
"""
import base64
import hashlib
import json
import os
import random
import sys
import time
import uuid

import requests
import urllib3

urllib3.disable_warnings()

BASE = "https://m.client.10010.com/mobileService"
UA = "okhttp/4.4.0"

# 设备信息（对齐真机手厅：APP_VERSION=android@11.0802，见脚本 COMMON_CONSTANTS）
DEVICE = {
    "version": os.environ.get("UNICOM_VERSION", "android@11.0802"),
    "netWay": os.environ.get("UNICOM_NETWAY", "Wifi"),
    "deviceModel": os.environ.get("UNICOM_DEVICE_MODEL", "Android"),
    "deviceBrand": os.environ.get("UNICOM_DEVICE_BRAND", "Xiaomi"),
    "deviceOS": os.environ.get("UNICOM_DEVICE_OS", "android11"),
    "isR4": "0",
    "provinceChanel": "general",
    "simCount": "1",
}
# ⚠️ deviceId 绝不能写死成一个固定值。
#    联通按「设备」限制可同时登录的账号数，同一个 deviceId 登录过多账号会直接返回
#    ECS1111「您在当前设备登录账号已达上限，请24小时后再试」，且冷却 24 小时。
#    这里改为**按手机号派生**：每个账号一个独立、且重装/重跑都稳定的设备指纹。
DEVICE_ID_OVERRIDE = os.environ.get("UNICOM_DEVICE_ID", "").strip()


def device_id_for(mobile):
    """按手机号派生 15 位十六进制 deviceId（与原写死值格式一致）。

    设置环境变量 UNICOM_DEVICE_ID 可强制覆盖（排查时用）。
    """
    if DEVICE_ID_OVERRIDE:
        return DEVICE_ID_OVERRIDE
    return hashlib.md5(("unicom-dev-" + str(mobile)).encode("utf-8")).hexdigest()[:15]


def gen_appid():
    """按手厅的 appId 结构生成一个（前缀随机 + 固定中段 + 后缀随机）。"""
    def rnd():
        return str(random.randint(0, 9))

    mid = ("912d306b5053abf90c7ebbb695887bc"
           "870ae0706d573c348539c26c5c0a878641fcc0d3e90acb9be1e6ef858a"
           "59af546f3c826988332376b7d18c8ea2398ee3a9c3db947e2471d32a49")
    return "%sf%saf%s%sad%s%s%s%s" % (rnd(), rnd(), rnd(), rnd(), rnd(),
                                      mid, rnd(), rnd())


def _session():
    s = requests.Session()
    s.trust_env = False          # 关键：绕过本机 http_proxy
    s.verify = False
    s.headers.update({"User-Agent": UA,
                      "Content-Type": "application/x-www-form-urlencoded"})
    return s


def _ts():
    return time.strftime("%Y%m%d%H%M%S")


def _reqtime():
    """手厅 reqtime 用 'YYYY-MM-DD HH:MM:SS' 格式。"""
    return time.strftime("%Y-%m-%d %H:%M:%S")


def send_code(mobile, appid=None):
    """发送短信验证码。返回联通原始响应 dict。

    ⚠️ 实测：本接口无论参数是否完整，一律返回
       {"rsp_code":"0000","rsp_desc":"验证码已发送"}，
       响应本身不具备区分度；能否真收到短信要看号码/出口 IP。
       所以这里按真机 APP 的参数尽量补全。
    """
    s = _session()
    d = dict(DEVICE)
    d.update({"mobile": mobile, "reqtime": _reqtime()})
    if appid:
        d["appId"] = appid
    r = s.post(BASE + "/sendRadomNum.htm", data=d, timeout=20)
    r.encoding = "utf8"
    try:
        return r.json()
    except Exception:
        return {"_raw": r.text[:300], "_status": r.status_code}


def login(mobile, code, appid=None):
    """
    用验证码登录，拿 token_online。
    返回 dict: {ok, code, msg, token_online, ecs_token, appid, raw}
    """
    # ⚠️ 实测结论：appId 必须是「该账号原有的」。
    #    传随机 appId -> {"code":"2","dsc":"请使用短信验证码登录进行身份验证!"}
    #    真 appId 或 不传 -> 正常走到验码阶段 {"code":"4","dsc":"验证码错误..."}
    #    所以这里绝不能再自动 gen_appid()，留空即可。
    appid = (appid or "").strip()
    did = device_id_for(mobile)
    s = _session()
    d = dict(DEVICE)
    d.update({
        "mobile": mobile,
        "password": code,          # ← 实测：验证码就走 password 这个字段
        "deviceId": did,
        "deviceCode": did,
        "timestamp": _ts(),
    })
    if appid:
        d["appId"] = appid
    r = s.post(BASE + "/radomLogin.htm", data=d, timeout=25)
    r.encoding = "utf8"
    try:
        js = r.json()
    except Exception:
        js = {"_raw": r.text[:400], "_status": r.status_code}

    tok = js.get("token_online") or ""
    ecs = js.get("ecs_token") or ""
    # 服务端可能在登录响应里回吐 appId，优先用它
    got_appid = js.get("appId") or js.get("appid") or appid
    ok = bool(tok)
    if ok:
        # 顺带把 ecs_token 也拿一下（脚本查流量要用）
        try:
            d2 = dict(DEVICE)
            d2.update({"token_online": tok,
                       "deviceId": did, "deviceCode": did,
                       "timestamp": _ts(), "step": "dingshi"})
            if got_appid:
                d2["appId"] = got_appid
            r2 = s.post(BASE + "/onLine.htm", data=d2, timeout=20)
            r2.encoding = "utf8"
            j2 = r2.json()
            tok = j2.get("token_online") or tok
            ecs = j2.get("ecs_token") or ecs
            got_appid = j2.get("appId") or j2.get("appid") or got_appid
        except Exception:
            pass
    return {
        "ok": ok,
        "code": js.get("code"),
        "msg": js.get("dsc") or js.get("rsp_desc") or js.get("msg") or "",
        "token_online": tok,
        "ecs_token": ecs,
        "appid": got_appid,
        "raw": js,
    }


def env_line(mobile, token_online, appid):
    """输出成面板/青龙环境变量 chinaUnicomCookie 的条目格式。"""
    return "%s#%s#%s" % (token_online, appid, mobile)


def _mask(m):
    m = str(m)
    return m[:3] + "****" + m[-4:] if len(m) == 11 and m.isdigit() else m


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cmd = sys.argv[1]
    if cmd == "genappid":
        print(gen_appid())
        return 0
    if cmd == "send":
        if len(sys.argv) < 3:
            print("用法: python unicom_token.py send <手机号>")
            return 1
        mob = sys.argv[2].strip()
        aid = sys.argv[3].strip() if len(sys.argv) > 3 else None
        js = send_code(mob, aid)
        print("[发送验证码] %s -> %s" % (_mask(mob), json.dumps(js, ensure_ascii=False)))
        return 0
    if cmd == "login":
        if len(sys.argv) < 4:
            print("用法: python unicom_token.py login <手机号> <验证码> [appId]")
            return 1
        mob, code = sys.argv[2].strip(), sys.argv[3].strip()
        appid = sys.argv[4].strip() if len(sys.argv) > 4 else None
        res = login(mob, code, appid)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if res["ok"]:
            print("\n环境变量条目:")
            print(env_line(mob, res["token_online"], res["appid"]))
        return 0 if res["ok"] else 2
    print("未知命令: %s" % cmd)
    return 1


if __name__ == "__main__":
    sys.exit(main())
