# AgentRouter-Checkin 使用文档

一个运行在青龙面板中的单文件 Python 定时签到脚本。无需数据库、无 Web 服务、无第三方依赖（仅 Python 标准库）。

- 脚本路径：`tasks/agentrouter-checkin/agentrouter_checkin.py`
- 站点：<https://agentrouter.org/>

## 1. 功能概览

- 从青龙环境变量读取任意数量账号（JSON 数组，动态 1～20 个）；
- 按配置顺序串行处理每个启用账号；
- 每个账号独立 Cookie 会话（按 username 保存），登录前尝试读取签到前余额；
- 使用网站用户名/邮箱 + 密码登录，登录可能触发当日签到（具体行为以站点为准）；
- 登录后读取最新余额，计算本次运行内余额变化；
- 单个账号失败不影响其他账号；
- 全部结束后发送一条飞书汇总（优先 Webhook，回退青龙 `notify.py`）；
- 遇到 Turnstile / 验证码 / MFA 不绕过，暂停该账号并记录原因。

## 2. 环境要求

| 项目 | 要求 |
|---|---|
| Python | 3.9+（青龙自带 python3 即可） |
| 第三方依赖 | 无（仅标准库：urllib、http.cookiejar、fcntl、json 等） |
| 网络 | 能访问 `agentrouter.org` 与飞书（建议全部经 Mihomo 代理） |
| 权限 | 脚本需要写 `AGENTROUTER_DATA_DIR`（默认 `/ql/data/agentrouter-checkin`） |

无需 `pip install`，无需 venv，无需 Chromium/Playwright。

## 3. 青龙环境变量

在青龙面板「环境变量」页添加：

| 变量 | 必填 | 说明 |
|---|---|---|
| `AGENTROUTER_ACCOUNTS` | 是 | 账号 JSON 数组，见下方示例 |
| `PROXY_URL` | 可选 | 显式代理，例如 `http://192.168.31.29:37890`；留空时自动使用标准环境变量 `HTTPS_PROXY`/`HTTP_PROXY`（青龙或容器级均可配置）；都没有则直连 |
| `FEISHU_WEBHOOK_URL` | 可选 | 飞书自定义机器人 Webhook；未配置时仅用青龙 notify.py。旧名 `AGENTROUTER_WEBHOOK_URL` 仍兼容 |
| `AGENTROUTER_DATA_DIR` | 可选 | 运行时数据目录，默认 `/ql/data/agentrouter-checkin` |
| `AGENTROUTER_BASE_URL` | 可选 | 默认 `https://agentrouter.org`，一般不用改 |
| `AGENTROUTER_TLS_MAX` | 可选 | 设为 `1.2` 时限制最高 TLS 1.2（用于排查 TLS 1.3 被中间设备中断） |

### 账号配置示例

```json
[
  {
    "username": "你的登录用户名或邮箱",
    "password": "你的密码",
    "enabled": true,
    "expected_name": "网站上的用户名（可选）"
  },
  {
    "username": "另一个账号",
    "password": "另一个密码",
    "enabled": true
  }
]
```

字段说明：

| 字段 | 必填 | 说明 |
|---|---|---|
| `username` | 是 | 登录用用户名或邮箱；同时作为账号唯一标识（重复会被拒绝） |
| `password` | 是 | 登录密码 |
| `enabled` | 是 | `true` / `false`；禁用账号不执行 |
| `expected_name` | 否 | 配置后启用严格身份对照：登录后以 `GET /api/user/self` 为准，比对返回的 `username` 或 `email`；不一致则该账号失败、余额不采用。不配置则“登录成功即成功”，名称差异仅提示 |

校验规则：JSON 必须合法；数量 1～20；username 唯一（忽略大小写）；密码非空；未知字段报错。任何错误都会列出全部问题并以退出码 2 结束，不启动登录。

## 4. 青龙任务配置

任务命令：

```text
cd /ql/data/scripts/<你的脚本目录> && python3 agentrouter_checkin.py --mode full
```

建议：

- 任务超时 ≥ 35 分钟；
- 如青龙支持“不允许并发”，请开启（脚本另有全局文件锁兜底）；
- 首次部署先跑 `--mode dry-run` 与 `--mode site-connectivity`，再跑单账号，最后再配 Cron；
- Cron 时间建议每天一次，避开你尚未验证的站点重置边界。

## 5. 运行模式

| 模式 | 命令 | 说明 |
|---|---|---|
| 全量 | `--mode full` | 按顺序执行全部启用账号 |
| 单账号 | `--mode single --account <username>` | 只执行指定账号（必须存在且启用） |
| 配置校验 | `--mode dry-run` | 仅解析配置并打印待执行列表，不登录 |
| 站点连通 | `--mode site-connectivity` | 仅请求 `/api/status`，不登录 |
| 飞书连通 | `--mode feishu-connectivity` | 发送一条测试消息，不访问站点 |
| 会话诊断 | `--mode session-check --account <username>` | 仅用已保存 Cookie 查询 `/api/user/self`，不登录；分别测试带/不带 `New-API-User` 头 |

## 6. 执行流程

1. 获取单一全局锁；锁冲突输出 `TASK_NOT_EXECUTED`，退出码 3，不执行账号、不发送通知；
2. 读取并校验 `AGENTROUTER_ACCOUNTS`；
3. 逐个处理启用账号：
   - 加载该账号会话（`data/sessions/<username>_<hash>.cookies` + `.json` 中的 user_id）；
   - 若会话有效：读取签到前余额 → 退出旧会话 → 确认退出；
   - 若会话无效/过期：签到前余额记为“未知”，直接登录；
   - 检查站点是否启用 Turnstile；启用则暂停该账号（不绕过）；
   - 用配置的用户名/密码登录，记录 `checked_in` 原始值；
   - 登录后重新获取用户信息，核对身份（配置了 `expected_name` 时严格比对）；
   - 读取签到后余额，计算变化（仅前后均成功时）；
4. 打印每个账号结果与汇总到青龙任务日志；
5. 发送一条飞书汇总；优先 Webhook，未配置/失败/结果不确定时回退青龙 `notify.py`。

## 7. 结果与通知

- 日志与推送中的账号标题使用站点返回的 username（失败时退回配置 username）；
- 余额按 `/api/status` 的 `quota_per_unit` 换算为美元显示，并保留原始 quota，例如 `$499.98（249988608 quota）`；
- 余额未知时显示“未知”，绝不显示为 0；
- `checked_in` 只记录原始值：`true` 显示“含义待验证”，`false` 显示“不解释为已签到”；
- 通知顺序：优先 `FEISHU_WEBHOOK_URL`（飞书）；未配置、明确失败或结果不确定时回退青龙 `notify.py`（结果不确定时可能重复发送，优先保证送达）；
- 通知失败不影响签到结果。

### 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 全部启用账号成功 |
| 1 | 部分账号失败/暂停/未执行 |
| 2 | 全部失败，或配置错误 |
| 3 | 锁冲突（`TASK_NOT_EXECUTED`） |

## 8. 数据与安全

运行时目录（默认 `/ql/data/agentrouter-checkin`）：

```text
data/
├── sessions/
│   ├── <username>_<hash>.cookies   # 每账号会话 Cookie（0600）
│   └── <username>_<hash>.json      # 会话附属信息：user_id（0600）
└── locks/
    └── global.lock                 # 单一全局锁
```

- 无数据库、无签到/余额历史持久化；
- 会话文件按 username 命名，包含有效 Cookie 与 user_id，视同凭据，请勿分享或提交 Git；
- 删除账号配置不会删除会话文件；确认永久不再使用时，可手动删除对应的两个会话文件；
- 账号密码仅存在于青龙环境变量，脚本不会写入文件或日志；
- 日志不会输出密码、Cookie、Token。

## 9. 常见问题

**Q：网络直连不通怎么办？**
任选其一：配置 `PROXY_URL`，或在青龙/容器环境配置标准 `HTTPS_PROXY`/`HTTP_PROXY`（脚本会自动使用）。启动日志会显示 `代理配置: PROXY_URL=已设置/未设置；环境代理=已设置/未设置`，可据此确认。

**Q：本地运行提示 `NOTIFY: 未配置 Webhook，使用青龙 notify.py`？**
本地没有青龙的 `notify.py`，且未配置 `FEISHU_WEBHOOK_URL` 时会出现；配置 Webhook 后会优先走 Webhook。青龙环境同理：Webhook 未配置或失败时才回退 `notify.py`。

**Q：提示 `FEISHU_FAILED: 未配置 FEISHU_WEBHOOK_URL`？**
脚本运行进程没有读到该变量。注意 `VAR=value` 不会传给子进程，环境变量文件需写 `export VAR=...`，或使用 `set -a; source env文件; set +a`；每个新终端都要重新加载。

**Q：提示 `BALANCE_FAILED` 且 message 为空？**

先看「诊断」那一行。`HTTP 200 success=False` 配合空 message，通常意味着返回体不是 JSON
（代理或 WAF 的拦截页、验证页）。脚本会把响应体开头一并打印，形如：

```
失败原因: BALANCE_FAILED
诊断: 首次: HTTP 200 success=False 非JSON body='<html>Blocked by Cloudflare</html>'
```

对照判断：

| 诊断特征 | 含义 | 处理 |
|:---|:---|:---|
| `非JSON body='<html>...'` | 出口 IP 被 WAF 拦 | 换代理节点，或确认代理是否改了响应 |
| `message=无权进行此操作，未登录且未提供 access token` | Cookie 没带上 | 检查会话文件权限、`data/` 是否可写 |
| `message=无权进行此操作，New-Api-User 与登录用户不匹配` | 头里的 user id 是旧的 | 删 `sessions/*.cookies` 与同名 `.json` 后重跑 |
| 直连正常、走代理失败 | 代理链路问题 | 换节点或绕过代理 |

> 实测：同一账号在本机直连与带浏览器 UA 的情况下均返回 `success=True`，
> 说明账号与凭据本身没问题，差异只在出口网络。

**Q：签到前余额一直是“未知”？**
说明运行开始时保存的会话未被站点接受。本站要求 `session` Cookie 与正确的 `New-API-User` 头同时匹配；脚本在登录后会把 user_id 保存到会话附属文件，第二次运行起才能复用会话读取签到前余额。首次运行（或会话过期）为未知属正常，脚本不会用历史余额冒充。

**Q：`checked_in=true` 但余额变化为 0？**
已实测同一天多次登录均返回 `true` 而余额不变，说明 `checked_in` 更可能是“今日已签到状态”，而非“本次登录新发奖励”。脚本只记录原始值，不据此宣称签到成功。

**跨日验证结论（2026-12-03）：** 同一账号连续两天首登余额分别为 `$1,460.02` 和 `$1,485.02`，差值恰好 `+$25.00`（12,500,000 quota，1 美元 = 500,000 quota）。可以确认：登录会触发签到，每日奖励 `$25`。

**`BALANCE_FAILED 登录后获取用户信息失败 HTTP 200` 的成因：** 站点要求 `session` Cookie 与 `New-API-User` 头同时匹配。HTTP 200 但 `success=false` 说明请求本身通了，只是头里的 user id 与 Cookie 归属不一致。脚本现在会自动降级重试（用登录返回的 id 重设头 → 去掉头），仍失败时会把每次尝试的真实返回写进错误信息，形如
`首次: HTTP 200 success=False message=... | 按登录返回 id 重试: HTTP 200 success=True`。

**Q：提示“登录返回账号与配置不一致”？**
当 `username` 配置为邮箱、而登录响应不含 email 字段时会出现该提示（不影响签到）。可配置 `expected_name` 为站点用户名启用严格对照；或忽略该提示。

**Q：出现 `HUMAN_ACTION_REQUIRED`？**
站点启用了 Turnstile/验证码/MFA。脚本不会绕过，该账号暂停；其他账号继续。此时需评估是否改用浏览器方案。

## 10. 尚未验证的站点行为

- `checked_in` 的准确语义；
- 登录是否必然触发签到、重复登录是否幂等；
- 每日签到重置时区；
- `quota` 单位与美元换算比例是否长期固定；
- 真实签到奖励金额；
- 会话 Cookie 的实际寿命；
- 风控是否对脚本请求启用 Turnstile/CAPTCHA/MFA。

以上均以真实账号的受控测试结果为准，脚本不会把未验证假设当作结论。
