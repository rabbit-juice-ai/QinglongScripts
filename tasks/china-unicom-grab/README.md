# 中国联通抢兑 100-10 话费券

基于 [`smallfawn/QLScriptPublic`](https://github.com/smallfawn/QLScriptPublic) 的 `daily/chinaUnicom.py`（v1.0.5）修改。
上游 5700 行未动，本地改动集中在抢兑逻辑、失效模块开关与死代码清理，见下方两张表。

## 与上游的差异（抢兑相关）

| # | 位置 | 改动 | 原因 |
|:---:|:---|:---|:---|
| 1 | `globalConfig.sign_config` | `run_grab_coupon`: `False` → `True` | 不开这个，任务到点只打印「已被子开关关闭，跳过」，不会报错 |
| 2 | 常量区 | 新增 `GRAB_PATTERN` 正则常量 | 上游是子串匹配 `"10" in p_name`，会同时命中「100元话费券」「满50减10」，锁错券 |
| 3 | `sign_grabCoupon` | 匹配条件 `str(GRAB_AMOUNT) in p_name and (...)` → `GRAB_PATTERN.search(p_name)` | 精确匹配「满100减10」，排除 `满100减100`、`满1000减10` 等 |
| 4 | `sign_grabCoupon` | 场次日志打印每场时间与商品数；未匹配时打印全场奖品名 | 排查「有没有 10 点/18 点场」「奖品真实名称」 |

## 本地维护记录（2026-12-05 清理与修复）

复查全脚本 211 个方法、134 个接口后做的改动，脚本从 5978 行降到 5605 行（净 −373 行）。

### 删除的死代码

| 位置 | 规模 | 判定依据 |
|:---|:---:|:---|
| `vote_cloud()` | 31 行 | 可达性分析：全脚本 0 处调用，唯一的引用方是它自己 |
| `WOCARE_ACTIVITIES` | 5 行 | 常量 0 引用；`ltzf_task` 里内联复制了同一份活动列表 |
| `cloudDiskUrls`：`onLine` / `query` / `aiMoveFile` / `vote` | 4 个键 | 从未经 `cloudRequest()` 调用，也无 `cloudDiskUrls[...]` 直接取用 |
| `cloudRequest` 的 `elif url_name == 'aiMoveFile'` 分支 | 15 行 | URL 键删除后该分支再无可能命中 |

### 修复的失效功能

| 功能 | 原状态 | 现状 |
|:---|:---|:---|
| 联通祝福 `ltzf_task` | 默认开启，但 `wocare.unisk.cn` 已 **NXDOMAIN**（AliDNS + Cloudflare DoH 双查一致），每次运行白等一次 DNS 超时 | `enable_ltzf` 默认改 `False`，`.get()` 兜底也改 `False`；日志明确写「服务端已下线」 |
| 新疆每日打卡 `xj_do_draw` | 写死 `"Jan2026Act"`，跨月后一直打已下线场次 | 改用 `XJ_ACTIVITY_ID`（按当前月自动生成，现为 `Dec2026Act`） |

### 已整块移除的失效功能（2026-12-05）

三项功能经实测确认在服务端已不可用，且无法在客户端修复，整块删除而非留开关：

| 功能 | 规模 | 移除原因 |
|:---|:---:|:---|
| 新疆客户日秒杀 `xj_usersday_task` | 18 行 | 接口新增必填 `flagBtn`，缺合法取值；只在每月 19–25 日触发，盲发必 500 |
| 河南商都 `shangdu_task_main` / `shangdu_get_sign_status` / `shangdu_sign_retry` | 80 行 | `app.shangdu.com` CNAME 到 `uniwaf.com`，根路径 404、API 路径持续 **502 Bad Gateway** |
| 云南生活 `yunnan_life_task` 及 10 个配套方法 + 6 个 `YUNNAN_LIFE_*` 常量 | 192 行 | `wsm.wx.yn10010.com` 全站 **412**，返回瑞数类动态 JS 挑战页，纯 `requests` 无法通过 |

连带清理：`regional_task` 去掉河南/云南分支，现仅保留新疆；`xj_task_main` 去掉客户日调用分支。脚本 5932 → 5605 行。

> 若日后联通恢复商都/云南服务，可从上游 `smallfawn/QLScriptPublic` 的 `daily/chinaUnicom.py` 取回对应方法块。

> 联通阅读 `enable_woread` 默认 `False` 属正常配置，并非失效：接口 `10010.woread.com.cn` 存活。

## 抢兑面额匹配

默认正则：

```regex
(?<![\d])10\s*元话费充值抵扣券
```

签到区兑换页的真实商品名是 `N元话费充值抵扣券`，N ∈ {1, 3, 5, 10, 18}，不写门槛。
「充值满 100 减 10」对应的是 **`10元话费充值抵扣券`**，不是字面的 `100-10`。

实测（2026-12-01 抓到的真实列表）：

| 奖品名 | 命中 |
|:---|:---:|
| 1元话费充值抵扣券 | — |
| 3元话费充值抵扣券 | — |
| 5元话费充值抵扣券 | — |
| **10元话费充值抵扣券** | ✅ |
| 18元话费充值抵扣券 | — |

换面额只需改环境变量，例如抢 18 元：`UNICOM_GRAB_KEYWORD=(?<![\d])18\s*元话费充值抵扣券`

## 文件

| 文件 | 说明 |
|:---|:---|
| `chinaUnicom_100_10.py` | 主脚本，5605 行，271 KB |

## 时序与重试（2026-12-01 实测修正）

首场 18:00 实跑失败，暴露三个问题，已修：

| 问题 | 原逻辑 | 现逻辑 |
|:---|:---|:---|
| 抢跑 | 等待循环 `remain > 0.5` 就跳出，实际在 **17:59:59** 发请求，服务端场次未开放返回 `0053` | 最后 1 秒改 20ms 细轮询，越过整点后再等 `UNICOM_GRAB_POST_DELAY`（默认 0.2s） |
| 狂点限流 | 5 次重试间隔仅 0.2s，两账号 5 秒内打 10 个请求，触发 `10048 活动过于火爆` / `10013 兑换规则达到上限` | 重试 8 次，普通失败间隔 1.2s，火爆/限流退避 2.0s |
| 同 IP 并发 | 两账号完全同时发请求 | 按账号序号错开 0.15s |

遇到 `10013 兑换规则达到上限` 会立即停止本轮（`🛑 [停止]`），不再空打。

### 可调参数

| 变量 | 默认 | 说明 |
|:---|:---:|:---|
| `UNICOM_GRAB_POST_DELAY` | `0.20` | 越过整点后延迟多少秒发请求。网络慢可加大到 0.5 |
| `UNICOM_GRAB_RETRY_TIMES` | `8` | 单轮最多提交次数 |
| `UNICOM_GRAB_RETRY_INTERVAL` | `1.2` | 普通失败后的重试间隔（秒） |
| `UNICOM_GRAB_BUSY_BACKOFF` | `2.0` | 火爆/限流后的退避（秒） |
| `UNICOM_GRAB_ACCOUNT_STAGGER` | `0.15` | 多账号之间的错开（秒） |
| `UNICOM_GRAB_DEBUG` | 空 | 设为 `1` 时打印接口原始返回，排查错误码用 |

## 配置

### 环境变量

| 变量 | 值 | 必填 |
|:---|:---|:---:|
| `chinaUnicomCookie` | `手机号#服务密码` 或 `token_online#AppId`，多账号用 `&` 分隔 | ✅ |
| `UNICOM_GRAB_ENABLE` | 是否抢兑：`true` / `false`。留空=开启 | — |
| `UNICOM_GRAB_FACE` | 券面额（元）：`10` / `18` / `5`…。留空默认 `10` | — |
| `UNICOM_GRAB_KEYWORD` | 完全自定义正则，优先级高于面额 | — |

### 抢兑开关与面额（不用改代码）

```bash
UNICOM_GRAB_ENABLE=true    # 想暂停抢券就改 false，脚本照常跑日常任务
UNICOM_GRAB_FACE=10        # 抢 10 元券；想抢 18 元就改 18
```

`UNICOM_GRAB_FACE` 会自动生成对应的奖品名正则，实测：

| 面额 | 命中 |
|:---:|:---|
| `5` | `5元话费充值抵扣券` |
| `10` | `10元话费充值抵扣券` |
| `18` | `18元话费充值抵扣券` |

均不会误伤其他面额。`UNICOM_GRAB_ENABLE=false` 时，日志会打印
「⚔️ [抢兑阶段] 已通过 UNICOM_GRAB_ENABLE 关闭，跳过」，签到等其他模块不受影响。

`UNICOM_GRAB_AMOUNT` 作为旧变量名仍兼容，优先级低于 `UNICOM_GRAB_FACE`。
面额必须是纯数字，填 `100-10` 会被忽略并回落默认值。

### 定时任务

| 名称 | 定时规则 | 命令 |
|:---|:---|:---|
| 联通抢券-10点 | `0 58 9 * * *` | `task chinaUnicom_100_10.py` |
| 联通抢券-18点 | `0 58 17 * * *` | `task chinaUnicom_100_10.py` |
| 联通日常攒积分 | `0 7 * * *` | `task chinaUnicom_100_10.py` |

**第三条不能省。** 9:58 / 17:58 会命中脚本里的 `grab_mode`（`hour in [9, 17] and 58 <= minute <= 59`），
只登录 + 抢券，签到、任务、权益超市全部跳过。抢兑消耗的是签到区攒的话费红包，没有日常任务余额不涨。

容器时区必须是 `Asia/Shanghai`，进容器 `date` 确认。

### 部署路径

放到青龙的 `scripts/` 目录，避开 `ql repo` 覆盖：

```bash
docker cp chinaUnicom_100_10.py qinglong:/ql/data/scripts/
```

老版本青龙的路径是 `/ql/scripts/` 和 `/ql/repo/`。

## 首次验证

先临时关掉耗时模块（`globalConfig` 第 99-107 行）：

```python
"enable_ltzf": False,
"enable_ttlxj": False,
"enable_market": False,
"enable_aiting": False,
"enable_security": False,
"enable_ltyp": False,
"enable_wostore": False,
"enable_regional": False,
```

手动执行一次，日志应出现：

```
📋 [调试] 场次(2): ['2026-12-01 10:00:00→5件', '2026-12-01 18:00:00→5件']
      ✅ 发现目标: 10元话费充值抵扣券 (ID: 26111014450612689)
🎯 最终锁定场次: [2026-12-01 10:00:00] 10元话费充值抵扣券
⏳ 距离开抢还有 6800 秒，大于5分钟，暂不等待...
```

判读方式：

- 场次里没有 18:00 → 删掉 17:58 那条，或改成实际时间
- 「未匹配到」+ 全场奖品列表 → 调整 `UNICOM_GRAB_FACE` 或 `UNICOM_GRAB_KEYWORD`
- 「话费红包: 总额 X 元」不够 → 抢到了也兑不出来，先攒余额

验证完把 8 个开关改回 `True`。

## 飞书推送

与 `agentrouter_checkin.py` 同样的做法：填**完整 Webhook URL** 即可，不必改代码。

### 配置

| 变量 | 说明 |
|:---|:---|
| `UNICOM_FEISHU_WEBHOOK` | 飞书自定义机器人完整地址，`https://open.feishu.cn/open-apis/bot/v2/hook/xxxx` |
| `FEISHU_WEBHOOK_URL` | 共用项。没设 `UNICOM_FEISHU_WEBHOOK` 时复用它，两个任务共用同一个机器人（旧名 `AGENTROUTER_WEBHOOK_URL` 仍兼容） |
| `UNICOM_FEISHU_SECRET` / `FSSECRET` | 机器人开了「签名校验」时填；不填就走免签名模式 |
| `FSKEY` | 兼容旧写法，只填 hook 后面那串 key 也能用 |
| `UNICOM_FEISHU_TIMEOUT` | 推送超时秒数，默认 10 |

### 推送时机

脚本原本只推 `notify=True` 的条目。抢券模式下会推：

- 🎉 抢兑成功（`notify=True`）
- 💔 抢兑失败的**第一次**结果（后续重试不再重复推）

日常模式下推签到结果、话费红包变动、权益超市抽奖、资产汇总等。

### 兜底顺序

```
UNICOM_FEISHU_WEBHOOK / FEISHU_WEBHOOK_URL 已配 → 直接 POST 飞书
        ↓ 失败或未配置
从青龙面板的 /ql/data/scripts（或 /ql/scripts）导入 notify.py 兜底
        ↓ 找不到
打印「未找到青龙面板的 notify.py，跳过兜底推送」
```

**本任务目录下不再附带 `notify.py`。** 这与 `agentrouter_checkin.py` 的做法一致：
只用青龙面板自带的通知模块，避免订阅把 `notify.py` 当成独立任务拉取。

未配置任何飞书变量时 `feishu_push` 返回 `None`，静默回退青龙面板的 `notify.py`；面板也没有时只打印一行提示，不影响任务结束。

## 已知限制

- 抢的是**签到区**的兑换券（`act.10010.com/SigninApp/new_convert/`）。若 100-10 在**权益超市**
  （优享权益、10 点开抢），本脚本未实现抢购，只实现了查询记录。看场次里能否翻到该商品即可判断。
- 接口限流返回 `0109`，无库存返回 `0108`，都不是封号。
- 上游 `daily/chinaUnicom.py` 最后更新是 2026-04-02，权益超市浇水等接口可能已失效（见上游 issue #296），
  不影响签到区抢券。
