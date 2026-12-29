# -*- coding: utf-8 -*-
"""
联通 token 获取 —— 本地版（可打包成 exe 双击运行）

源码运行:  python unicom_token_web.py [端口]
打包:      python -m PyInstaller --onefile --noconsole --name UnicomToken unicom_token_web.py

页面功能:
    手机号 / 验证码 / appId(选填)
    [尝试网页发码] -> sendRadomNum.htm，按联通要求由本人完成验证
    [登录]       -> radomLogin.htm，返回 token_online
    结果区给出可直接粘进环境变量 chinaUnicomCookie 的条目: token_online#appId#手机号
"""
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unicom_token as U  # noqa: E402

# ---------------------------------------------------------------- 已知账号
# ⚠️ 本程序**不内置任何账号/号码数据**，可安全分享。
# 若程序同目录存在 known_appids.json（格式 [{"mobile":"...","appId":"..."}]）则读取它，
# 用于页面上的「常用」按钮；没有该文件时功能照常，只是没有快捷填充。
DEFAULT_KNOWN = []


def _exe_dir():
    """exe 所在目录（打包后）或脚本目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def load_known():
    for d in (_exe_dir(), os.path.dirname(os.path.abspath(__file__))):
        p = os.path.join(d, "known_appids.json")
        if os.path.exists(p):
            try:
                v = json.load(open(p, encoding="utf-8"))
                if isinstance(v, list) and v:
                    return v
            except Exception:
                pass
    return DEFAULT_KNOWN


KNOWN = load_known()

PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>获取登录信息 · 本地版</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f6f8;font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:#1f2329}
.wrap{max-width:560px;margin:36px auto;background:#fff;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.06);padding:28px 32px 24px}
h1{font-size:18px;margin:0 0 4px}
.sub{color:#8a9099;font-size:12px;margin-bottom:18px}
label{display:block;margin:14px 0 6px;font-size:13px;color:#4e5969}
input,select{width:100%;padding:9px 12px;border:1px solid #dcdfe6;border-radius:8px;font-size:14px;outline:none;background:#fff}
input:focus,select:focus{border-color:#3b7cff;box-shadow:0 0 0 2px rgba(59,124,255,.12)}
.row{display:flex;gap:8px}
.row>input,.row>select{flex:1;min-width:0}
button{cursor:pointer;border:none;border-radius:8px;padding:9px 14px;font-size:13px;background:#eef1f6;color:#1f2329;white-space:nowrap}
button:hover{background:#e3e8f0}
button.primary{background:#3b7cff;color:#fff;width:100%;padding:11px;font-size:15px;margin-top:22px}
button.primary:hover{background:#2f6ae0}
button:disabled{opacity:.55;cursor:not-allowed}
.tip{color:#8a9099;font-size:12px;margin-top:6px}
.out{margin-top:20px;display:none}
.out.show{display:block}
.out h3{font-size:13px;margin:0 0 8px;color:#4e5969}
pre{background:#f7f8fa;border:1px solid #eceff3;border-radius:8px;padding:12px;overflow:auto;font-size:12px;white-space:pre-wrap;word-break:break-all;margin:0 0 12px}
.msg{margin-top:14px;padding:10px 12px;border-radius:8px;font-size:13px;display:none}
.msg.show{display:block}
.msg.ok{background:#e8f6ed;color:#186a3b}
.msg.notice{background:#fff6df;color:#79500b}
.msg.err{background:#fdecec;color:#a8281f}
dialog{width:min(460px,96vw);border:0;border-radius:12px;padding:16px;color:inherit}
dialog::backdrop{background:rgba(20,30,45,.45)}
dialog .row{align-items:center;justify-content:space-between}
dialog iframe{display:block;width:100%;height:min(60vh,500px);border:0;margin-top:10px}
.foot{margin-top:22px;padding-top:14px;border-top:1px solid #f0f2f5;display:flex;justify-content:space-between;align-items:center}
.foot span{color:#a8adb5;font-size:12px}
.foot button{background:#fff;border:1px solid #e3e6eb;color:#8a9099;font-size:12px;padding:6px 12px}
.foot button:hover{background:#fdecec;color:#a8281f;border-color:#f6d5d2}
</style></head><body>
<div class="wrap">
  <h1>获取登录信息</h1>
  <div class="sub">联通 token 获取 · 本机直连中国联通</div>

  <label>手机号 *</label>
  <div class="row">
    <input id="mobile" maxlength="11" placeholder="输入手机号" inputmode="numeric">
    <button id="btnPick">常用</button>
  </div>

  <label for="code">短信验证码 *</label>
  <div class="tip">如果中国联通 App 已发来登录验证码，直接填入即可。网页发码可能需要本人完成联通安全验证。</div>
  <div class="row">
    <input id="code" maxlength="8" placeholder="短信验证码" inputmode="numeric" autocomplete="one-time-code">
    <button id="btnSend">尝试网页发码</button>
  </div>

  <label>appId（选填，留空即可）</label>
  <div class="row">
    <input id="appId" placeholder="留空 = 由服务端签发">
    <button id="btnGen">清空</button>
  </div>
  <div class="tip" id="appidTip">⚠️ 别填「随机生成」的 appId —— 会返回 code=2。留空最稳。</div>

  <button class="primary" id="btnLogin">登 录</button>

  <div class="msg" id="msg" role="status"></div>

  <div class="out" id="out">
    <h3>环境变量条目（可直接粘进 chinaUnicomCookie）</h3>
    <pre id="envline"></pre>
    <div class="row" style="margin:-6px 0 14px"><button id="btnCopy">复制</button></div>
    <h3>原始返回</h3>
    <pre id="raw"></pre>
  </div>

  <div class="foot">
    <span>关闭本窗口不会退出程序</span>
    <button id="btnQuit">关闭程序</button>
  </div>
</div>
<dialog id="verify" aria-labelledby="verifyTitle">
  <div class="row">
    <strong id="verifyTitle">中国联通安全验证</strong>
    <button id="cancelVerify">取消</button>
  </div>
  <div class="tip">请在下方联通官方页面完成验证，验证后将继续请求短信。若页面无法使用，可取消并在中国联通 App 获取验证码。</div>
</dialog>
<script>
const $=id=>document.getElementById(id);
function showMsg(t,kind='err'){const m=$('msg');m.textContent=t;m.className='msg show '+kind;}
function hideMsg(){$('msg').className='msg';}
async function post(url,data){
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  return await r.json();
}
function verifyWithUnicom(context){
  const origin='https://img.client.10010.com';
  const url=new URL(context.url);
  const dialog=$('verify');
  if(url.origin!==origin || url.pathname!=='/loginRisk/index.html' ||
     url.username || url.password || !dialog.showModal) return '';
  return new Promise(resolve=>{
    const frame=document.createElement('iframe');
    frame.title='中国联通官方验证页';
    frame.referrerPolicy='no-referrer';
    frame.sandbox='allow-scripts allow-same-origin allow-forms';
    const timer=setTimeout(()=>finish(''),300000);
    function finish(token){
      clearTimeout(timer);
      window.removeEventListener('message',receive);
      frame.remove();
      dialog.close();
      dialog.oncancel=$('cancelVerify').onclick=null;
      resolve(token);
    }
    function sendContext(){frame.contentWindow?.postMessage(context,origin);}
    function receive(event){
      if(event.origin!==origin || event.source!==frame.contentWindow) return;
      const data=event.data;
      if(data?.code==='myLoad') sendContext();
      if(data?.code==='0001') finish('');
      if(data?.code==='0000' && typeof data.resultToken==='string' &&
         /^[!-~]{1,4096}$/.test(data.resultToken)) finish(data.resultToken);
    }
    dialog.oncancel=$('cancelVerify').onclick=e=>{e.preventDefault();finish('');};
    window.addEventListener('message',receive);
    frame.onload=sendContext;
    frame.src=url.href;
    dialog.append(frame);
    dialog.showModal();
  });
}
$('btnSend').onclick=async()=>{
  const m=$('mobile').value.trim();
  if(!/^1\\d{10}$/.test(m)){showMsg('请输入正确的 11 位手机号');return;}
  const controls=['btnSend','btnLogin','mobile','appId','btnGen','btnPick'];
  controls.forEach(id=>$(id).disabled=true);
  $('btnSend').textContent='请求中…';hideMsg();
  try{
    let j=await post('/api/send',{mobile:m,appId:$('appId').value.trim()});
    if(j.status==='verification'){
      const resultToken=await verifyWithUnicom(j.context);
      j=await post('/api/send/verify',{id:j.id,resultToken});
    }
    showMsg(j.desc||j.msg||'无法确认发码结果',j.status==='unconfirmed'?'notice':'err');
  }catch(e){showMsg('请求失败：'+e);}
  finally{
    controls.forEach(id=>$(id).disabled=false);
    $('btnSend').textContent='尝试网页发码';
  }
};
$('btnGen').onclick=()=>{$('appId').value='';hideMsg();};
$('btnLogin').onclick=async()=>{
  const m=$('mobile').value.trim(),c=$('code').value.trim(),a=$('appId').value.trim();
  if(!/^1\\d{10}$/.test(m)){showMsg('请输入正确的 11 位手机号');return;}
  if(!c){showMsg('请输入验证码');return;}
  $('btnLogin').disabled=true;$('btnLogin').textContent='登录中…';hideMsg();$('out').className='out';
  try{
    const j=await post('/api/login',{mobile:m,code:c,appId:a});
    if(j.ok){
      showMsg('登录成功','ok');
      $('envline').textContent=j.envline||'';
      $('raw').textContent=JSON.stringify(j.raw,null,2);
      $('out').className='out show';
    }else{
      showMsg('登录失败：'+(j.msg||'未知错误'));
      $('raw').textContent=JSON.stringify(j.raw,null,2);
      $('out').className='out show';
    }
  }catch(e){showMsg('请求失败：'+e);}
  $('btnLogin').disabled=false;$('btnLogin').textContent='登 录';
};
$('btnCopy').onclick=async()=>{
  const t=$('envline').textContent||'';
  try{await navigator.clipboard.writeText(t);showMsg('已复制到剪贴板','ok');}
  catch(e){const r=document.createRange();r.selectNode($('envline'));getSelection().removeAllRanges();getSelection().addRange(r);document.execCommand('copy');showMsg('已复制','ok');}
};
$('btnQuit').onclick=async()=>{
  if(!confirm('确定要关闭本地程序吗？')) return;
  try{await post('/api/quit',{});}catch(e){}
  document.body.innerHTML='<div style="text-align:center;margin-top:120px;font:16px/2 \\'Microsoft YaHei\\',sans-serif;color:#8a9099">程序已关闭，可以直接关掉这个页面了。</div>';
};
fetch('/api/known').then(r=>r.json()).then(j=>{
  window.__known=(j.list||[]);
  if(!window.__known.length){const b=$('btnPick'); if(b) b.style.display='none';}
});
$('btnPick').onclick=()=>{
  const list=window.__known||[];
  if(!list.length){showMsg('没有内置的常用账号');return;}
  const names=list.map((x,i)=>((i+1)+'. '+(x.mobile||'(无号码)')));
  const s=prompt('选择常用账号，填序号：\\n'+names.join('\\n'));
  const i=parseInt(s,10)-1;
  if(i>=0&&i<list.length){
    $('mobile').value=list[i].mobile||'';
    $('appId').value=list[i].appId||'';
    hideMsg();
  }
};
</script></body></html>
"""


class SmsServer(ThreadingHTTPServer):
    """仅在本机内存中保留待本人验证的发码请求，五分钟后清理。"""

    def __init__(self, address, handler):
        super().__init__(address, handler)
        self.pending = {}
        self.lock = threading.Lock()

    def service_actions(self):
        now = time.monotonic()
        with self.lock:
            for key, (expiry, _) in list(self.pending.items()):
                if now >= expiry:
                    del self.pending[key]

    def begin_verification(self, request, context):
        url = context.get("url")
        if (not isinstance(url, str) or not re.fullmatch(
                r"https://img\.client\.10010\.com/loginRisk/index\.html(?:[?#]\S*)?", url)
                or str(context.get("type") or "") in ("", "4")
                or not isinstance(context.get("mobile"), str) or not context["mobile"]):
            return None
        key = secrets.token_urlsafe(24)
        with self.lock:
            if len(self.pending) >= 8:
                return U.sms_error("待验证请求过多，请稍后再试。")
            self.pending[key] = (time.monotonic() + 300, request)
        return {"ok": False, "status": "verification", "id": key, "context": context,
                "desc": "请在联通官方页面完成安全验证。"}

    def finish_verification(self, key, token):
        with self.lock:
            entry = self.pending.pop(key, None)
        if not entry or time.monotonic() >= entry[0]:
            return U.sms_error("验证已过期或已使用，请在中国联通 App 获取验证码。")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,4096}", token):
            return U.sms_error("未完成安全验证，已停止发码请求。")
        # 令牌由联通验证页签发并由联通校验。若再次要求验证，提示使用 App。
        return U.submit_sms(entry[1], result_token=token)


class H(BaseHTTPRequestHandler):
    server_version = "UnicomToken/1.0"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/api/known":
            self._send(200, json.dumps({"list": KNOWN}, ensure_ascii=False))
        else:
            self._send(404, "{}")

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin and origin not in ("http://127.0.0.1:%d" % self.server.server_port,
                                     "http://localhost:%d" % self.server.server_port):
            self._send(403, "{}")
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            data = {}
        try:
            if self.path == "/api/send":
                result = U.request_sms(str(data.get("mobile", "")).strip(),
                                       str(data.get("appId", "")).strip() or None,
                                       on_verification=self.server.begin_verification)
                self._send(200, json.dumps(result, ensure_ascii=False))
            elif self.path == "/api/send/verify":
                result = self.server.finish_verification(str(data.get("id", "")), data.get("resultToken"))
                self._send(200, json.dumps(result, ensure_ascii=False))
            elif self.path == "/api/appid":
                self._send(200, json.dumps({"appid": U.gen_appid()}, ensure_ascii=False))
            elif self.path == "/api/login":
                m = str(data.get("mobile", "")).strip()
                c = str(data.get("code", "")).strip()
                a = str(data.get("appId", "")).strip()
                res = U.login(m, c, a)
                res["envline"] = U.env_line(m, res["token_online"], res["appid"]) if res["ok"] else ""
                self._send(200, json.dumps(res, ensure_ascii=False))
            elif self.path == "/api/quit":
                self._send(200, json.dumps({"ok": True}, ensure_ascii=False))
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self._send(404, "{}")
        except Exception as e:
            self._send(500, json.dumps({"ok": False, "msg": "服务端异常: %s" % e}, ensure_ascii=False))


def _msgbox(title, text):
    """打包成 --noconsole 后，出错至少弹个框，不然用户什么都看不到。"""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
    except Exception:
        pass


def pick_port(start):
    for p in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


def main():
    port = pick_port(int(sys.argv[1]) if len(sys.argv) > 1 else 8899)
    url = "http://127.0.0.1:%d/" % port
    try:
        srv = SmsServer(("127.0.0.1", port), H)
    except Exception as e:
        _msgbox("启动失败", "本地服务启动失败：\n%s" % e)
        return 1
    print("本地联通 token 获取工具已启动：%s" % url)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        import traceback
        _msgbox("程序异常", "%s\n\n%s" % (e, traceback.format_exc()[-1200:]))
        sys.exit(1)
