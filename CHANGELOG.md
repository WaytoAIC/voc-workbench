# Changelog

## Unreleased

## v0.4.2 · 2026-12-28

- GitHub 匿名版本接口暂时不可用时，改查同一公开仓最新正式版的签名附件。签名、文件摘要及确认要求不变。
- If GitHub's metadata service is unavailable, the updater verifies the signed manifest from the same repository's latest stable release.

- Mac 无窗口启动会等待本机服务就绪，核对端口、工作台会话和版本。若端口已被其他服务占用，保留原服务并提示。支持补登记独立安装的看图复刻工具 1.1.1。
- On macOS the launcher now checks readiness, port, session and version before reporting success. It leaves other services untouched. Existing standalone Screenshot to Skill 1.1.1 installations can also join.

## v0.4.1 · 2026-12-28

- 设置页列出每款已接入产品的版本，方便升级后核对。
- Settings now display the installed version of each linked product.

## v0.4.0 · 2026-12-28

- Mac 独立安装可与看图复刻工具统一查新版。网页与 AI 共享每日记录，一次确认整批升级。
- Independent Mac installations can share daily checks, approval and rollback with Screenshot to Skill.

## v0.3.2 · 2026-12-27

- 在设置中直接查看验签环境与最近一次升级的备份编号。升级完成、自动重启后，确认框会同时显示新版本和备份编号。
- Settings show signature verification readiness and the latest backup ID. The success message includes the backup ID after the workbench restarts.

## v0.3.1 · 2026-12-27

- 重新打开工作台时自动使用项目里已就绪的验签环境。遇到无法核实任务状态的情况，保留原程序并说明需要的权限。
- 保留升级当天的检查记录，网页和 AI 继续共用。接入指南补充了依赖准备、重新打开和验收步骤。
- The public server and update CLI reuse a working project virtual environment on restart. Failed process checks now stop installation with an actionable error.
- A completed upgrade counts as today's check across the browser and CLI. The guide now covers setup and restart verification.

## v0.3.0 · 2026-12-27

- 新增正式版每日检查、明天提醒和确认升级。网页与 AI 共用检查记录，老用户可从 Git 或 ZIP 安装接入。
- 安装前校验签名并备份程序，自动检查原有品线，遇到自定义程序改动会停止。分析数据与配置留在本地。
- Added daily stable release checks, deferral and approval from the browser or AI. Existing Git and ZIP copies can enroll once.
- Updates verify signatures, back up code, check product lines and stop on local code changes. Local data and configuration stay in place.

- 评论明细跟随款式、主题和评价类型筛选，显示日期、来源和匿名编号。行动卡分开标注本款与外部视频反馈。首页和行动页共用状态统计，明确展示上限和演示数据。
- Review details now follow variant and topic filters. Video comments are grouped by source, and the dashboard uses the same action counts as the action list.

## v0.2.1 · 2026-12-22

- **修时间线**：品线数据目录的 `_eval/` 里有两份以上评测结果（`eval-<日期>.json`）时，`现场分析/timeline.py` 会报错退出。现在按日期排好再读，「模型打标」卡取最新一份；数据目录还不存在时自己建。
- **打标评测**（`现场分析/tag.py`）：
  - `eval` 的结果写进品线数据目录的 `_eval/`，时间线读得到。以前的结果在 `现场分析/_eval/`，挪过去就能接着显示。
  - 带 `--n` 或 `--golden` 的算试跑，另存成 `试跑-<时间>.json`，不盖当天的正式结果，也不进时间线。
  - 没过校验的模型原始回复写到品线数据目录的 `_eval/bad/`，`golden-build` 从品线数据目录抽样。
- **行动卡巡检**（`现场分析/actions.py check --draft`）：巡检稿写进品线数据目录，每周提交的清单也带上它；没有行动卡、又没接飞书时，只提示一句「还没有行动卡」就正常退出。
- **每周运转**（`现场分析/weekly.py`）：没有自动提交时，终端和最后「完成」那行都写明原因；数据目录在 `.gitignore` 里就跳过提交，不再报「git add 失败」。「资产沉淀」功能卡和工作台「运行记录」下面那句话也按实际情况写。
- **导评论、导退货、拉评论**（`现场分析/_tools/` 的 `import_reviews.py`、`import_events.py`、`ss_pull.py`）默认都写进同一个数据目录，和别的脚本一样。原来没设 `VOC_DATA_DIR` 时写在 `现场分析/` 下面。用 `voc2` 的不受影响。
- **每周运转拉起来的脚本和它用同一份口径**：原来 `VOC_CONFIG` 写相对路径、从别的目录启动时，它们读不到这份口径。没有 `dashboard.py` 时跳过看板并写明，不算失败。
- `VOC_DATA_DIR` 写相对路径时，按当前目录换成绝对路径。
- 每周自动提交只带它自己管的那几类文件（数据、报告、看板、行动卡、时间线、周报）。以前会把你已经 `git add`、还没提交的别的文件一起提交掉。仓里有合并没做完时跳过提交，并说明原因。
- `weekly.py --help` 只打印说明，参数打错就停。以前不管写什么都会直接开跑，会花额度、写飞书。
- 导退货：`docs/数据接入引导.md` 第二条命令原来照抄会报「找不到 voc.config.json」，已补全；`import_events.py` 打印的下一步命令也带上你设的 `VOC_CONFIG`、`VOC_DATA_DIR`。
- `.gitignore` 补了几行：真实店铺数据（`_real/`）、接口原始返回和站外采集原文（里面有评论人的名字）、运行日志、没过校验的模型回复、和飞书往来的中间文件，都不进 git。

## v0.2.0 · 2026-12-17

- 产品总览加三块：好评里的「但是」、买家自己在补救、谁在买和用在哪；接入引导写清新词表怎么配。

## v0.1.0 · 2026-12-12

- 第一个公开版：亚马逊 + TikTok 两个平台放一起看的 VOC 工作台，带浴室地垫示例品线和数据接入引导。
