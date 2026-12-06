# Strategy 盯盘

这是放在你自己 Windows 电脑上的后台程序。它看 Strategy Inc（原 MicroStrategy，纳斯达克：MSTR）和优先股 STRC 的公开信息，一有新的重要动静就在本机弹出通知，并写进本地日志。

程序不连接 Grok Bot，不交易，不保存私钥，不导入钱包，不登录券商或交易所，也不需要付费 API。

电脑必须醒着，而且你已经登录。睡眠、休眠、关机之后，这一段时间不会检查，也不会补发通知。合上笔记本盖子通常也会睡。用接通电源时，把「设置 → 系统 → 电源 → 屏幕和睡眠」里的睡眠改成「从不」。

## 它看什么

1. **SEC 备案（最重要）**  
   公司 CIK `0001050446`。每轮请求两处官方地址：
   - 8-K Atom：<https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0001050446&type=8-K&dateb=&owner=exclude&count=10&output=atom>
   - 备案列表 JSON：<https://data.sec.gov/submissions/CIK0001050446.json>  
   其中一处打不开时，另一处继续用。8-K 和 8-K/A 会下载正文，抽出比特币买入、STRC 回购、美元储备和现金。10-Q、10-K、424B5、424B3、S-3、FWP 只发标题和链接，不整本下载。代理征求文件（DEFA14A）和内部人表格（Form 3、4）默认不看，避免刷屏。要加表格，改 `config.yaml` 的 `sec.forms`。

2. **X 上的一手帖**  
   默认盯两个人已核对过的公开账号：Michael Saylor 的 `@saylor`，以及公司账号 `@Strategy`。大约每 60–90 秒看一次，比新闻稿改写更快。第一次只记下已经公开的帖，之后的新帖才弹窗。正文里出现做空、死亡螺旋、出售比特币、停止回购等词时，标题加上「重要」。详见下面「X」一节。

3. **公司官网新闻**  
   <https://www.strategy.com/press>。不少网络会收到 403，程序记下后跳过，不影响 SEC。

4. **比特币链上**  
   默认不看。下面「地址」一节说明原因。你核对过地址并写进配置之后，才会用 mempool.space，失败再试 blockstream.info。净转出或净转入达到 100 BTC，或单笔占该地址转账前余额 25% 且不少于 10 BTC 时提醒。提醒里会写明：这是你填的地址。

5. **新闻**  
   必应新闻、谷歌新闻、Seeking Alpha 的 MSTR 源、Yahoo Finance 的 MSTR 源、财联社电报、华尔街见闻快讯、东方财富。宽来源必须提到 MSTR、STRC、MicroStrategy、Strategy Inc、微策略或 Saylor 才提醒。同一标题或同一链接只提醒一次。做空、死亡螺旋、出售比特币、停止回购、脱锚、回售、增发、美元储备这类词会在标题前加上「重要」。某一家打不开就跳过，下一轮再试。

第一次成功拉到某个来源时，只把当前已经存在的条目记下来，不补发历史通知。之后才对新条目弹窗。

## 它不看什么

- 不看股价，也不判断 STRC 现在是不是在 100 美元附近。
- 不替你下单，不保存助记词、私钥或交易所账号。
- 不使用付费数据，也不要求你注册行情账户。
- 不登录 X，不保存 Cookie、密码或开发者密钥。
- 不把 Arkham 或其他人标注的钱包当成公司官方地址。

## 安装

需要 Windows 10 或 Windows 11，以及 Python 3.11 或更高版本。

1. 打开 <https://www.python.org/downloads/windows/>，安装时勾选 **Add python.exe to PATH**。
2. 把这个文件夹放到一个固定位置，例如 `D:\StrategyWatch`。不要放在会同步锁文件的网盘目录里。
3. 双击 `install.bat`，等到窗口写「安装完成」。
4. 用记事本打开 `config.yaml`，把 `sec_user_agent` 里的 `please-set-your-email@example.com` 换成你自己的邮箱。SEC 要求自动访问带上能联系到你的名字和邮箱，否则可能返回 403。这个邮箱只出现在发给 sec.gov 的 User-Agent 里。
5. 双击 `start.bat`。

右下角任务栏会出现一个橙色圆点图标，有时收在向上的箭头里。鼠标放上去显示「Strategy 盯盘」。右键可以立即检查、演练一条 8-K、打开日志、打开配置、退出。

启动后会有一条「盯盘已在运行」的通知。那只是告诉你程序活着。已经公开的旧 8-K 不会逐条再报。

不要用「以管理员身份运行」。管理员会话的图标可能出现在另一套桌面上，你看不见。

## 开机自动运行

双击 `install-autostart.bat`。它在你的启动文件夹写入 `StrategyWatch.vbs`，登录后在你的桌面会话里启动。通知需要这个会话。

取消：双击 `remove-autostart.bat`。

也可以自己在「任务计划程序」里建任务：触发器选「当用户登录时」，操作选启动程序，程序填这个文件夹里的 `.venv\Scripts\pythonw.exe`，参数填 `run.pyw` 的完整路径，起始于填这个文件夹。勾选只在用户登录时运行。不要选「不管用户是否登录都要运行」，那样没有桌面，弹不出通知。

把文件夹挪到别的盘之后，再运行一次 `install-autostart.bat`。

## 停止

- 右键托盘图标，选「退出」。
- 或者双击 `stop.bat`。

只关掉 `start.bat` 那个一闪而过的黑窗口，后台还在。要停掉后台，用上面两种办法之一。

## 通知长什么样

通知是简体中文，带来源和链接。完整句子写在 `data\alerts.log`（UTF-8）。Windows 弹窗较短，打不开链接时以日志里的地址为准。

可选的手机路径，默认全空，不填也能用：

- `telegram.bot_token` 和 `telegram.chat_id`：向 @BotFather 建一个机器人，把令牌和你的 chat id 填进 `config.yaml`。
- `webhook.url`：有新提醒时 POST 一段 JSON，字段是 `title`、`body`、`url`、`source`、`important`。
- `email`：填写 SMTP 主机、端口、账号、密码、发件人和收件人后才发信。密码只留在本机的 `config.yaml`。

`config.yaml` 已被 git 忽略。不要把令牌贴到聊天或网盘公开链接里。

日志和状态：

| 文件 | 内容 |
| --- | --- |
| `data\alerts.log` | 每一条提醒 |
| `data\app.log` | 运行和失败记录 |
| `data\state.json` | 已经见过的备案号、链接、交易号 |
| `data\status.json` | 上一轮各来源是否成功 |
| `data\simulate-state.json` | 演练用的已读记录，和正式监控分开 |

同一备案号、同一新闻链接或标题、同一交易号不会第二次弹窗。想让某一份 8-K 再报一次，用记事本从 `data\state.json` 的 `filings` 里删掉那个 accession，保存后等下一轮。想把「当前列表」重新当作已读、不补发历史，删掉整个 `data\state.json` 再启动。

## 演练

双击 `simulate.bat`，或在这个文件夹打开命令行运行：

```bat
.venv\Scripts\python.exe run.pyw --simulate
```

它读 `fixtures\recorded-8k-atom.xml` 里已经公开的 2026-11-30 8-K，再读本地摘录，不访问网络。

- 第一次轮询：提醒 1 条。Windows 上会弹出标题带「演练」的通知，`data\alerts.log` 增加一行。
- 紧接着的第二次轮询：提醒 0 条。
- 再运行一次脚本：两条都是 0。要重看弹窗，删掉 `data\simulate-state.json`。

演练文案写明这是本地演练，不是新备案。

开发机上也可以跑离线测试：

```bat
.venv\Scripts\python.exe -m unittest discover -s tests
```

## 轮询和网络

默认间隔（另加一点随机抖动，失败时退避，最长约 15 分钟）：

| 来源 | 间隔 |
| --- | --- |
| SEC | 约 45–65 秒，用来赶上新出现的 8-K |
| X | 约 60–90 秒，用来赶上新帖 |
| 链上 | 约 3 分钟，而且只有填了地址才请求 |
| 新闻 | 约 7 分钟 |
| 官网 | 约 15 分钟 |

每次 HTTP 超时 25 秒，失败重试 3 次。SEC 两处请求之间至少隔 0.25 秒，远低于 SEC 公布的每秒 10 次上限。发给 sec.gov 和 data.sec.gov 的 User-Agent 用配置里的说明；其他网站用普通浏览器标识，因为公司官网会拦脚本标识。

大陆网络下，谷歌新闻和 sec.gov 有时慢或被重置。单次失败会记在 `data\app.log` 和 `data\status.json`，下一轮再试，不会占满 CPU。华尔街见闻在境外 DNS 上可能解析失败，在国内一般可用；失败同样只跳过这一家。

## X

默认账号，都是核对过才写上的：

- `@saylor`：Michael Saylor。账号简介写明他是 Strategy 创始人兼董事长。
- `@Strategy`：公司账号。2026 年公司新闻稿写明直播在 <https://x.com/Strategy>，并让投资者回复 `@Strategy`。简介是 Bitcoin Treasury Company，企业认证。
- `@MicroStrategy` 是软件部门账号，简介写明它是 `@Strategy` 的 software branch。默认不盯。要加别的账号，写进 `config.yaml` 的 `x.accounts`，`enabled: false` 可以关掉某一个。

程序不要求你登录 X，也不保存 Cookie 或开发者密钥。每轮按顺序试这些公开地址，用上第一个能解析出时间线的：

1. `syndication.twitter.com` 的公开嵌入时间线（X 自己的嵌入页，不需要密钥）。
2. `fxtwitter.com/{账号}/feed.xml`
3. `fixupx.com/{账号}/feed.xml`
4. `xfixup.com/{账号}/feed.xml`

后三个是同一个免费公开服务的镜像，只读 RSS，不需要账号。只提醒该账号自己发出的帖。转推别人的帖，链接作者不是这个账号，不会报。

提醒是简体中文，带 `@账号`、正文摘录和帖子链接 `https://x.com/账号/status/编号`。同一帖子编号只报一次。

**在中国大陆，x.com 和这些镜像经常被重置或打不开。** 每个地址大约 8 秒连不上就换下一个，避免把 SEC 的检查拖住。某一轮全部失败时，程序在 `data\app.log` 记一笔，跳过 X，SEC、新闻、官网和链上照常跑。下一轮会再试；连续失败会把 X 这一路的间隔拉长，最长约 15 分钟，避免空转。你的 Windows 如果设置了系统代理，或者设置了 `HTTPS_PROXY`，请求会走那个代理。电脑连不上 X、也没有可用代理时，这一路会一直安静。那时最快的官方来源仍然是 SEC 备案。

## 比特币地址

2026-11-30 用 SEC 全文检索查了 CIK 0001050446 在 2020-01-01 至 2026-11-30 的 8-K、10-K、10-Q，「bc1」的命中数是 0。2026-02-19 的 10-K 写明托管方是 Coinbase Custody Trust Company, LLC、Anchorage Digital Bank N.A. 和 Fidelity Digital Assets，没有给出地址：

<https://www.sec.gov/Archives/edgar/data/1050446/000105044626000020/0001050446-26-000020.txt>

公开报道里，公司也表示不发布钱包地址（例如 <https://www.ccn.com/education/crypto/strategys-bitcoin-holdings-not-verifiable-on-chain-por-vs-sec-filings/>，2025-11-17）。Arkham 等网站的标注没有公司确认，所以这里一个都不预填。

你若从自己相信的材料里核对到地址，再写进 `config.yaml`：

```yaml
chain:
  addresses:
    - address: "bc1q..."
      label: "你自己的称呼"
      source: "你核对到的那一页链接"
  alert_btc: 100
```

地址格式不对会被跳过，并写进 `data\app.log`。

## 2026-11-30 那份 8-K 里的数字

这些是备案里的快照，不是实时价格，程序也不会拿它们做行情。

2026-11-30 提交的 8-K（accession `0001193125-26-480940`，事项 7.01 和 8.01）覆盖 2026-11-23 至 2026-11-29：买入 1,195 枚比特币，花费 7,150 万美元；累计持仓 852,500 枚，累计均价 75,424 美元；回购 STRC 2,316,243 股，金额 2.271 亿美元；期末美元储备 37.1 亿美元，美元现金 8.106 亿美元。原文：

<https://www.sec.gov/Archives/edgar/data/1050446/000119312526480940/0001193125-26-480940-index.htm>

STRC 是永续优先股。公司说过希望市价靠近 99–100 美元，那是目标，不是合同里的挂钩或兑付保证。另一项更硬的现金节点，是 2027-09-15 前后约 10.1 亿美元的可转债持有人回售，而不是 2027 年一季度。程序不倒计时。它会在备案写出卖出比特币、动用大额储备、停止 STRC 回购，或新闻出现做空、死亡螺旋、现金耗尽、脱锚这类说法时提醒你。

## 常见问题

**右下角没有图标。** 点任务栏末尾的箭头。看 `data\app.log` 最后几行。确认没有用管理员身份启动。

**有日志，没有弹窗。** 打开「设置 → 系统 → 通知」，允许 Python 或 StrategyWatch 发通知，并关掉专注助手。提醒正文仍在 `data\alerts.log`。

**SEC 一直 403。** 把 `sec_user_agent` 改成包含你真实邮箱的一句英文说明，保存后双击 `stop.bat`，再双击 `start.bat`。

**官网一直失败。** 这很常见。SEC 那一路不受影响。

**链上没有任何提醒。** `addresses` 是空的时候本来就不会请求区块链。

**X 一直没有帖子提醒。** 先看 `data\app.log` 里有没有「拉取失败」。大陆网络打不开 X 时这是正常的，SEC 仍在看备案。有系统代理后再开一次 `start.bat`。第一次成功只会记下已有的帖，不会把旧帖补报出来。

**想只跑一轮看看网络。** 在文件夹里执行 `.venv\Scripts\python.exe run.pyw --once`。第一轮成功后，新提醒数应是 0，因为当前备案被记成已读。
