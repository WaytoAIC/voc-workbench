## 🚀 Way to AIC | 通往 AI 电商之路
---
### 🌐 官网 Website
- https://waytoaic.com
- https://www.waytoaic.com
---

### 👥 社群招募 Community
`Way to AIC 社群招募 | WaytoAIC.com`

<p align="center">
  <img src="https://github.com/user-attachments/assets/d9f8bbf4-2056-4780-975d-86c885b52bab" width="70%">
</p>

---

### 📣 公众号 WeChat Official Account
`维正 WaytoAIC`

<p align="center">
  <img src="https://github.com/user-attachments/assets/71c71a5c-e68a-4f30-9afb-f2b056619991" width="300">
</p>

---

### 🧠 知识星球 Xiaozhixing
`AI电商之路 WaytoAIC`

<p align="center">
  <img src="https://github.com/user-attachments/assets/9eccef07-0e84-45a7-a415-affcb18c928d" width="200">
  <img src="https://github.com/user-attachments/assets/4e99fbc3-1981-4fee-b113-c9821141102d" width="400">
</p>

---

### 🧩 About Way to AIC

**AIC = AI Commerce**

在 AI 重塑商业的时代，我们希望和每一个拥抱 AI 的卖家：

- 找到场景
- 定义问题
- 积累能力
- 设计系统

共同通往 AI 电商之路。

> Way to AIC 不是教学，不是工具，
> 而是一条所有电商人共同走的进化之路。

### WaytoAIC 理念 | Principles

| 中文 | English |
|---|---|
| 场景先于方法 | Context before method |
| AI 的价值来自真实业务场景，而不是技术本身。 | AI creates value through real business contexts, not through technology alone. |
| 问题先于答案 | Problem before answer |
| 定义问题，比拥有工具更重要。 | Defining the problem matters more than collecting tools. |
| 系统胜过技巧 | System over tricks |
| 技巧是术，系统才是道，决定卖家的上限。 | Tricks are tactical; systems define long-term leverage and ceiling. |
| 共创优于独行 | Co-creation over solo progress |
| 我们相信，真正的进化发生在共同探索的过程中。 | Real evolution happens through shared exploration. |

---

# VOC 工作台（亚马逊 + TikTok）

把买家评论、带货视频和视频评论区放在一起看，回答三件事：**买家在说什么、和竞品比怎么样、每个声音该用什么行动接**（改产品、做内容说清楚、客服履约……），再跟着行动卡看做了有没有用。

- 一个工作台、多条品线，每条品线一份口径（标签词表、用户旅程、该谁改）。
- 产品总览除了「最该改的 3 件事」，还单独列出：好评里的「但是」（给了 4–5 星还在说的问题）、买家自己在补救（另垫防滑垫、自己裁剪……）、谁在买和用在哪。
- 两个平台的评论放进同一套标签：亚马逊评论 + TikTok 商品卡评论 + TikTok 视频评论区。
- 页面上的数字全部由脚本算，模型只负责读评论、写中文意思、归类（只能用口径里的词）。
- 基本分析在本机运行，只用 Python 标准库。安装新版前用 cryptography 验证官方签名。

## 已经安装过工作台？

**请先保留原目录。** 可让 AI 在原目录准备验签环境，确认后再升级。接入后正常打开即可，无需手动激活项目的 .venv。第一次按 [老用户接入指南](docs/云更新.md) 操作，Git 克隆和 ZIP 解压版都可以接入。以后每天第一次打开工作台或请 AI 工作时会检查正式版。点击「立即升级」或向 AI 确认后，自动备份、安装并验证。侧边栏「设置」显示验签状态和最近的备份编号，也可以点「检查更新」。「更新数据」只处理评论和业务数据。

Already installed? Keep your existing folder and follow the [one-time setup](docs/云更新.md). Both Git and ZIP installations can opt in. The app checks stable releases once per local day. It asks before installing, backs up program files and keeps your data in place. Install cryptography in the project .venv once. The public server and updater reuse this environment on restart. Settings show verification readiness and the latest backup ID.

自带一条示例品线「浴室地垫」：TikTok 4 款 + 亚马逊 3 款，约 1500 条评论、58 条带货视频、257 条品类爆款视频及评论区，全部是 2026-12 拉的真实公开数据。

## 三分钟跑起来

```bash
git clone https://github.com/WaytoAIC/voc-workbench.git
cd voc-workbench
python3 -m unittest discover -s tests
```

```bash
工作台/voc2 up
```

打开 http://127.0.0.1:8796 。Windows 上没有 bash 的话，用 `python 工作台/serve.py --port 8796`。

要求 Python 3.9 及以上。只看示例不需要任何 key；要给新评论打标、重算内容侧，照 `.env.example` 在根目录建 `.env` 填一个模型（Anthropic 兼容或 OpenAI 兼容的都行）。

## 接自己的平台和数据

**把这个仓库交给你的 AI（Claude Code、Codex、Cursor……），跟它说「照 docs/数据接入引导.md 帮我接上我的数据」。**

[docs/数据接入引导.md](docs/数据接入引导.md) 是写给 AI 看的：先问你 6 个问题（品类、平台、有没有店、手上有什么数据、能不能花钱、要不要内容侧），再一步步建品线、起草词表让你确认、接评论、打标、重算、验收。三条接评论的路：

| 你手上有 | 怎么接 | 花钱吗 |
|---|---|---|
| 评论表（后台、插件、第三方工具导出的 CSV / Excel） | `工作台/voc2 import <品线> 表.csv <商品编号> [平台]` | 不花 |
| 数据接口（卖家精灵、FastMoss、Kalodata、店铺 API……） | AI 照引导写一个适配器，花钱前先报价等你确认 | 按接口 |
| 什么都没有 | 网页上复制评论成表，再走第一条 | 不花 |

亚马逊、TikTok 之外的平台（Shopee、Temu、抖音、独立站）数据一样能进来，引导第 8 节写了要改哪几处显示。

## 目录

```
lines.json                 品线登记表（第一条是默认品线）
品线/浴室地垫/              示例品线：voc.config.json 口径 + 数据/ 每个商品一个文件夹
工作台/serve.py             本机服务和页面（index.html + skin.css）
工作台/voc2                 命令入口：up / calc / tag / import / pull / content / weekly / eval / test
现场分析/                   计算：pipeline（一条命令算完）、analyze、content、loop（行动卡）、tag（打标）
现场分析/_tools/            取数和导入：import_reviews（评论表）、import_events（退货 / 客服）、fm_pull / fm_content / tk_hot（TikTok）、ss_pull（亚马逊）
skills/评论闭环/            不用工作台也能跑的三个 skill：评论变行动卡 / 归类抽查 / 行动卡复盘
agent/voctk/               「问 Agent」面板背后那个 Agent 的人设和技能说明（参考用）
docs/数据接入引导.md         接自己的数据，给 AI 读
```

## 示例数据要知道的

- **对标品不是自家产品**：示例里没有自家店铺，拿 TikTok 美区浴室地垫 28 天销量第 1 的那款当「对标品」练手。退货、换货、客服消息这几块是空的。
- **评论是按时间倒序拉的最近一段**，不是全量；占比按这段样本算。
- **达人账号名换成了代号**（达人001…），原视频不在仓库里（是别人的作品），页面上的视频位没有画面。
- **带「演示」标记的是造的**：三张在跑的行动卡（D-01 到 D-03）的进度和数字、对标品的周曲线。C 开头的行动卡和「声音 → 用什么接」表是真实数据算的。
- 词表和「每个声音用什么接」的规则是按样本起草的起步口径，不是结论。
- 示例里的评论原话来自平台公开页面，只供学习这套方法，请不要另作他用。

## 这套工作台里，别人电脑上用不了的部分

- 「问 Agent」面板接的是作者本机的 Hermes Agent，换台电脑一般连不上；直接在 Claude Code / Codex 里对着这个仓库问就行（它会先读 `AGENTS.md`）。
- 拉数脚本（`fm_pull.py`、`ss_pull.py`、`tk_hot.py`）是按作者的 FastMoss、卖家精灵、TikHub 账号写的，要用得先有对应账号；没有就走评论表导入。
- 飞书同步（行动卡进多维表格、周报发群）口径里是空的，要用自己填。

## 测试

```bash
python3 -m unittest discover -s tests
```

几秒跑完，不联网、不花钱。

## 许可

MIT。示例数据只供学习使用。

由 [Way to AIC](https://github.com/WaytoAIC) 出品。

## 统一更新 · Shared updates

可选接入[看图复刻工具与 VOC 统一更新](docs/云更新.md)。Mac 上每天只提醒一次。One daily prompt covers both linked products on macOS.
