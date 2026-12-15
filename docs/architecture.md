# 「饼多多」系统架构与扩展手册

本文档说明「饼多多」的数据流、文件契约、状态判定口径，以及未来扩充新执行年份或新行业公司时的标准流程。

---

## 1. 整体架构与数据流

项目采用「**Python 数据管道 + 纯静态前端**」的双轨解耦架构：

```mermaid
flowchart LR
    CNINFO["巨潮资讯公开年报"] -->|"make collect-locked"| CACHE["data/cache/pdf/<br/>本地 PDF 原件缓存"]
    CACHE -->|"make sections"| SEC["data/processed/sections.json<br/>经营计划章节页码索引"]
    CACHE --> VERIFY["src/bingduoduo/verify.py<br/>原句/页码/SHA-256 强校验"]
    CURATED["data/curated/<br/>plans/*.json + ledgers/*.json"] --> VERIFY
    VERIFY -->|"make build-data"| JSON["web/src/data/site-data.json<br/>前端标准化数据包"]
    JSON -->|"make build-web"| WEB["web/dist/<br/>纯静态网页产物"]
```

核心设计原则：
- **单一事实来源**：`config/companies.json` 定义公司与行业，`data/curated/` 保存全部已核验业务数据，`src/bingduoduo/schemas.py` 定义状态枚举与口径说明，前端直接消费构建产物 `site-data.json`，前后端零重复定义。
- **确定性构建**：相同输入永远产出完全一致的 `site-data.json`，无随机时间戳污染 Git 历史。
- **原生多维扩展**：数据结构已原生支持多行业（`industry`）、多交易所（`sse` / `szse` / `bse`）与多执行年份（`data/curated/ledgers/{year}.json`），后续扩充无需改表结构或重写前端。

---

## 2. 核心数据契约

### 2.1 公司配置：`config/companies.json`

每家公司显式声明 7 个字段：`code`（6 位股票代码）、`name`（简称）、`org_id`（巨潮机构 ID）、`exchange`（`sse` / `szse` / `bse`）、`industry`（所属行业）、`market`（市场）、`cap_tier`（盘口）。

### 2.2 历年经营计划：`data/curated/plans/{code}.json`

按公司代码拆分存放，记录 2021–2025 各份年报中提出的下一年度经营计划：
- `report_year`：年报报告期（如 `2023`）
- `planning_year`：计划执行年份（恒等于 `report_year + 1`，如 `2024`）
- `report_id`：对应 `data/manifest/reports.json` 中的巨潮公告 ID
- `topic` / `plan_summary`：计划主题与白话摘要
- `source_page` / `source_quote`：PDF 物理页码与可逐字核验的年报原句

### 2.3 年度对账账本：`data/curated/ledgers/{year}.json`

按执行年份组织（例如 `2024.json` 对应 2023 年报计划 vs 2024 年报实绩）：
- 公司级字段：
  - `plan_report_id` / `result_report_id`：显式绑定前后两份年报公告 ID（彻底避免遇到「修订版 / 更新版」多版本年报时指代不清）
  - `score`：当前为 `null`，预留未来评分模型字段 `{ value, methodology, note }`
  - `target_shift`：跨年目标变化摘要、值得追问的问题，以及前后两年计划的 PDF 原句对照
- 条目级字段（`items`）：
  - `id`：全局唯一编号（如 `000002-2024-01`）
  - `metric` / `target` / `actual`：经营指标、原定计划、披露实绩
  - `status`：严格受控的六类状态枚举
  - `plan_page` / `plan_quote` 与 `result_page` / `result_quote`：前后两年报的物理页码与原句

---

## 3. 六类状态判定口径

| 状态 | 归类 | 判定标准 | 是否强制要求实绩原句 |
| :--- | :--- | :--- | :---: |
| **达标** | 量化有结论 | 实际披露结果达到或超过上年所提年度目标。 | 是 |
| **部分兑现** | 量化有结论 | 实际方向一致但低于目标值，或仅完成了多项计划中的一部分（如完成率 85%）。 | 是 |
| **未达标** | 量化有结论 | 实际结果与目标方向相反，或核心量化目标明显落空（如预期增长却下滑）。 | 是 |
| **方向性口号** | 定性表态 | 原计划仅作定性表态，未给出可核对的数字或验收标准（如“跑赢大势”）。 | 否 |
| **待核实** | 证据待核 | 原计划有具体事项或数字，但次年年报未按同口径披露实际结果，暂无法判定。 | 否 |
| **未到期** | 跨期未至 | 跨多年期目标在当前年报观察期内尚未到达承诺截止时间。 | 否 |

---

## 4. 自动更新与复核

### 日常入口

1. 运行 `make sync-pilot-dry`。只下载、校验并切片，输出预估 Token 和人民币费用。加 `LIMIT=1` 只看第一家。免费模式仅使用本地缓存和巨潮公开服务。
2. 执行 `cp -n .env.example .env`，在项目根目录 `.env` 填入 `DEEPSEEK_API_KEY`。进程环境变量优先。默认官方地址 `https://api.deepseek.com` 下兼容旧名 `deepseek-chat`，实际调用 `deepseek-flash` 非思考模式。自定义地址按填写的模型原名发送。
3. 运行 `make sync-pilot LIMIT=1` 或 `make sync-pilot` 处理试点。先在临时目录合并名单，整批通过才发布。后续用 `make sync` 检查正式名单。可在 Make 命令后加 `ARGS=--dry-run`。慎用 `ARGS=--force`，它会重新付费抽取选中公司的全部年份，允许覆盖既有人工记录。
4. macOS 用 `make schedule-install` 安装用户级 `~/Library/LaunchAgents/com.bingduoduo.sync.plist`。每周日当地时间 09:00 在登录会话执行 `make sync`，输出追加至 `data/cache/sync.log`。安装时记录工具搜索路径，密钥从项目根目录加载。用 `make schedule-uninstall` 卸载。手动和定时同步共享文件锁。
5. 单独登记公司可运行 `PYTHONPATH=src python3 -m bingduoduo add-company 600519 --industry 白酒消费 --cap-tier 大盘 --market A股`。程序核对巨潮在市 A 股、代码、机构 ID 和公告板块，按代码去重。批量登记用 `PYTHONPATH=src python3 -m bingduoduo add-pilot`。这两个命令立即写入注册表，未补齐数据前全量验收可能报缺失，请接着运行完整的 `make sync`。要求所有公司具备共同覆盖期的年报。

### 年报、抽取和发布

- 每次检查[巨潮](https://www.cninfo.com.cn/)公告至上海当天，保留原清单及旧版本哈希。按公司、报告期、披露日和公告 ID 排序，优先采用最新有效版。修订版独立留档。新报告期按公司逐步接入，所有公司齐备再推进共同覆盖年份。
- 计划按报告期处理。执行年 Y 的账本使用 Y−1 年报计划、已核验计划条目、Y 年报实绩和 Y 年报的下一年计划。物理页从封面 1 开始，每页前标注页号。计划优先保留经营目标，最多 1.6 万字。实绩保留财务摘要、经营回顾、产销量、项目进展等，最多 3 万字。未找到同口径数据应标待核实。
- 计划按单份公告 ID、账本按前后两份公告 ID 判断变化。已核验且版本未变则跳过。成功指纹写入 `data/cache/extract_state.json`。未被引擎登记的既有数据按人工记录保护，丢失缓存时也如此。中断后可复用 `data/cache/verified/` 的相同输入响应，复用仍须重新校验。
- 请求超时或限流等临时故障最多退避重试两次。模型输出先组装成正式结构，校验 Schema、年份、状态、计划和实绩原句、前后目标引文。只有忽略空白后在指定 PDF 页连续命中才通过。失败回传错误和原文，最多再修正两次。仍不通过则把历次输出和错误留在 `data/cache/review_queue/{kind}-{code}-{year}.json`。可核对原件、调整切片或换模型重跑。网络中断、密钥或余额错误直接停止，不发布半批数据。
- 暂存区全部通过 `verify` 后逐文件原子写入，复验生成站点数据，再打包部署版和离线版。网页打包失败可修复前端环境后用 `make build` 重建。引文通过只证明出处，不能自动保证摘要、统计口径、完成率或跨年解释正确。
- 估费采用 [DeepSeek 公开价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 的高峰未命中缓存口径，每百万输入/输出 Token 按 Flash 2/8 元、V4 Pro 9/27 元。其他模型沿用 Flash 参考价。免费模式按输入每字符约 1 Token、缺失计划预留 1500 Token，每次计划/对账分别预估输出 1500/2500 Token，不包含重试。实际运行汇总接口返回的 usage，最终以账单为准。

### 试点核实记录

2026-12-15 使用巨潮股票检索与历史公告逐家交叉核对，50 个公司年度共 54 份 PDF（含多版本）。下表链接指向各报告期最新版本。试点盘口为项目筛选标签，按[腾讯行情](https://qt.gtimg.cn/q=sh600519,sh603369,sh600199,sz300750,sz300776,sh603105,sh601012,sz002475,sz002273,sz002962)当日约 14:50 总市值快照分档，小于 100 亿元为小盘，100 至不足 500 亿元为中盘，500 亿元起为大盘。只用于本轮试点，未重分原有房企，也不会随行情自动变动。

| 公司 | 盘口 | 2021 | 2022 | 2023 | 2024 | 2025 |
| --- | --- | --- | --- | --- | --- | --- |
| 贵州茅台 | 大盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-03-31/1212755849.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-03-31/1216281757.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-03/1219506510.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-03/1222993920.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-17/1225114741.PDF) |
| 今世缘 | 中盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-16/1212941015.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-29/1216694799.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-30/1219917783.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-30/1223416277.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225245218.PDF) |
| 金种子酒 | 小盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-06-15/1213706916.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-28/1216661964.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-30/1219921926.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-29/1223383407.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225245578.PDF) |
| 宁德时代 | 大盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-22/1213027750.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-03-10/1216084559.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-03-16/1219313047.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-03-15/1222806982.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-03-10/1225002214.PDF) |
| 帝尔激光 | 中盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-27/1213134768.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-06-05/1216993848.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-26/1219825873.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-26/1223307342.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-03-31/1225055756.PDF) |
| 芯能科技 | 小盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-26/1213104873.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-03-16/1216128999.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-03-30/1219470105.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-25/1223278867.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-25/1225185631.PDF) |
| 隆基绿能 | 大盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-28/1213161635.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-07-13/1217282698.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-30/1219925312.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-05-07/1223477802.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225251647.PDF) |
| 立讯精密 | 大盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-28/1213171817.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-28/1216646576.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-25/1219799516.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-26/1223326862.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-15/1225104908.PDF) |
| 水晶光电 | 中盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-03-10/1212533829.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-12/1216377741.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-03-22/1219373237.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-10/1223043452.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-18/1225122418.PDF) |
| 五方光电 | 小盘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-22/1213021550.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-20/1216478926.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-26/1219831084.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-26/1223306396.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225236106.PDF) |
