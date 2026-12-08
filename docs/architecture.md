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

每家公司显式声明 5 个字段：`code`（6 位股票代码）、`name`（简称）、`org_id`（巨潮机构 ID）、`exchange`（`sse` / `szse` / `bse`）、`industry`（所属行业）。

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
| **达标** | 量化有结论 | 存在同口径实际结果，且达到或超过原定目标 | 是 |
| **部分兑现** | 量化有结论 | 存在同口径实际结果，但低于原定目标或仅完成部分子项 | 是 |
| **未达标** | 量化有结论 | 存在明确反向结果或同口径实绩证明未达成（如要求压降费用却上升） | 是 |
| **方向性口号** | 定性表态 | 原计划未设具体数字、比例或验收阈值（如“跑赢大势”“高品质交付”） | 否 |
| **待核实** | 证据待核 | 次年年报未披露同口径实数，或原目标统计范围/分母不明确 | 否 |
| **未到期** | 跨期未至 | 跨多年目标在当前观察年份尚未到期 | 否 |

---

## 4. 后续扩充操作指南

### 扩充新的执行年份（例如补齐 2025 年对账）

1. 确认目标年份的前后两份年报已在 `data/manifest/reports.json` 与 `data/cache/pdf/` 中就绪（目前 5 家房企 2021–2025 年报均已本地缓存）。
2. 新建 `data/curated/ledgers/2025.json`，填入 `execution_year: 2025`、`plan_report_year: 2024`、`result_report_year: 2025` 及各公司对账条目。
3. 运行 `make verify && make test` 验证全部原句精确命中 PDF。
4. 运行 `make build`，前端顶部年份下拉框会自动出现「2025 执行年」选项，无需改动任何前端代码。

### 扩充新的行业或公司

1. 在 `config/companies.json` 中追加公司记录（填好 `code`、`name`、`org_id`、`exchange`、`industry`）。
2. 运行 `make collect` 下载新公司年报 PDF，运行 `make sections` 切分展望与计划章节。
3. 新建 `data/curated/plans/{code}.json`，并在对应年份的 `data/curated/ledgers/{year}.json` 中追加该公司对账。
4. 运行 `make verify && make build`，前端会自动出现行业筛选器与新公司条目。
