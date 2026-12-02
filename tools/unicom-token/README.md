# 联通 Token 获取工具（UnicomToken）

在**自己电脑上**运行的小程序，用「手机号 + 短信验证码」换联通的 `token_online`，
供 `tasks/china-unicom-grab/` 里的抢兑脚本使用。

**本目录只保存源码。** Windows 版 `UnicomToken.exe`（16 MB）和安卓版 `.apk`
已在 `.gitignore` 中排除，需要时从原始发布来源获取，或按下文自行运行源码。

## 为什么需要它

抢兑脚本的 `chinaUnicomCookie` 支持三种格式，其中「账号密码」模式最省事但要存明文密码；
Token 模式只保存一个短期凭证，更安全。token 有效期通常几天到几周，过期后需要重新获取。

## 文件

| 文件 | 说明 |
|:---|:---|
| `src/unicom_token.py` | 命令行版：发码、登录、生成 appId |
| `src/unicom_token_web.py` | 网页版：本地起 `127.0.0.1:8899`，浏览器操作 |

两个脚本功能相同，网页版只是给命令行套了个界面。

## 运行

```bash
pip install requests
python src/unicom_token_web.py
```

浏览器会自动打开 `http://127.0.0.1:8899/`。填手机号 → 发送验证码 → 填 6 位验证码 →
**appId 留空** → 登录 → 复制生成的条目。

命令行方式：

```bash
python src/unicom_token.py send  18600000000
python src/unicom_token.py login 18600000000 123456
```

输出形如：

```
token_online#appId#手机号
```

## 填进青龙

把结果填到青龙环境变量 `chinaUnicomCookie`：

```
chinaUnicomCookie = token_online#appId#18600000000
```

多账号用 `&` 或换行分隔：

```
chinaUnicomCookie = token1#appid1#18600000000&token2#appid2#15600000000
```

## 注意事项

**appId 必须留空。** 传随机生成的 appId 会返回 `code=2 请使用短信验证码登录进行身份验证`。
脚本里 `gen_appid()` 仅作调试用途，正常流程不要填。

**收不到短信属于正常现象。** 发码接口无论参数是否完整都返回「验证码已发送」，
响应没有区分度。稳妥做法是在手机「联通 APP」里自己点获取验证码，把码填进来。

**`ECS1111 设备登录账号已达上限`** 是联通按设备限制可同时登录的账号数。
本版已改为按手机号派生 deviceId（每个账号一个独立设备指纹），不会再撞这个限制。
需要强制指定时设 `UNICOM_DEVICE_ID`。

**隐私：** 所有请求从本机发出，不经过第三方服务器；不保存手机号和验证码；
只有点「复制」时结果才进剪贴板。但工具本身不是官方产品，使用前请自行评估风险。

## 相关环境变量

| 变量 | 作用 |
|:---|:---|
| `UNICOM_DEVICE_ID` | 强制指定设备 ID（默认按手机号派生） |
| `UNICOM_VERSION` | 手厅版本号，默认 `android@11.0802` |
| `UNICOM_NETWAY` / `UNICOM_DEVICE_MODEL` / `UNICOM_DEVICE_BRAND` / `UNICOM_DEVICE_OS` | 设备参数覆盖 |
