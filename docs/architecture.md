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
    VERIFY -->|"make build-data"| JSON["web/public/data/<br/>清单、目录、公司、年度检索"]
    JSON -->|"make build-offline"| HTML["饼多多.html 或离线精选包"]
    JSON -->|"make build-web"| WEB["web/dist/<br/>纯静态网页产物"]
```

- `web/public/data/manifest.json` 包含快照元信息、市场、状态定义、年度统计和首页预览。版本指纹取所有分片在填入版本号前的规范 JSON 摘要。目录只含公司身份、分类、年度紧凑统计和自选轮换所需的目标变化短摘要。
- 在线启动仅加载清单与目录。打开公司或添加对比时读取 `companies/{code}.json`。全局搜索先查目录，输入目标关键词再查各执行年 `search/{year}.json` 中的指标、目标与实际结果。命中公司时可点击继续搜索经营目标。
- `web/build-offline.mjs` 调用 Python 从分片按范围选取公司，复用在线汇总、排名和索引生成函数。离线包将相同路径的分片内联在 HTML 中。两种模式共用 `web/src/data/store.ts` 和同一套组件。

---

## 2. 核心数据契约

### 2.1 公司配置：`config/companies.json`

公司身份包含代码 `code`、简称 `name`、巨潮机构 ID `org_id`、交易所 `exchange` 和市场 `market`，可选 `listed_date`（`YYYY-MM-DD`）用于识别新股上市前年份；未登记时不推断上市前状态。试点与正式名单使用相同契约。

### 分类快照

[中上协 2026 年上半年分类结果](https://sp.capco.org.cn:82/file/202609/gwfile/2026shangbangupiaodaima.pdf) 以 2026-06-30 为期末，表中页码为 PDF 物理页。中证指数按 2026-12-15 的三份成分表交叉核对，分别为[沪深300](https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/000300cons.xls)、[中证500](https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/000905cons.xls)、[中证1000](https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/000852cons.xls)。三份表分别含 300、500、1000 个不同代码，已检查日期一致且无交叉。其余五家公司在这三份表中都没有匹配。指数链接会滚动更新，历史版本以快照内原件哈希为准。两份快照统一用于各执行年，不能据此推断历年归属。

| 代码 | 公司 | 门类 | 大类 | 物理页 | 指数分组 |
| --- | --- | --- | --- | --- | --- |
| 000002 | 万科A | K 房地产业 | 70 房地产业 | 1 | 其他 |
| 600048 | 保利发展 | K 房地产业 | 70 房地产业 | 86 | 沪深300 |
| 001979 | 招商蛇口 | K 房地产业 | 70 房地产业 | 15 | 沪深300 |
| 601155 | 新城控股 | K 房地产业 | 70 房地产业 | 107 | 中证500 |
| 002244 | 滨江集团 | K 房地产业 | 70 房地产业 | 22 | 中证500 |
| 600519 | 贵州茅台 | C 制造业 | 15 酒、饮料和精制茶制造业 | 95 | 沪深300 |
| 603369 | 今世缘 | C 制造业 | 15 酒、饮料和精制茶制造业 | 120 | 其他 |
| 600199 | 金种子酒 | C 制造业 | 15 酒、饮料和精制茶制造业 | 89 | 其他 |
| 300750 | 宁德时代 | C 制造业 | 38 电气机械和器材制造业 | 64 | 沪深300 |
| 300776 | 帝尔激光 | C 制造业 | 35 专用设备制造业 | 65 | 中证1000 |
| 603105 | 芯能科技 | D 电力、热力、燃气及水生产和供应业 | 44 电力、热力生产和供应业 | 114 | 其他 |
| 601012 | 隆基绿能 | C 制造业 | 38 电气机械和器材制造业 | 106 | 沪深300 |
| 002475 | 立讯精密 | C 制造业 | 39 计算机、通信和其他电子设备制造业 | 28 | 沪深300 |
| 002273 | 水晶光电 | C 制造业 | 39 计算机、通信和其他电子设备制造业 | 23 | 中证500 |
| 002962 | 五方光电 | C 制造业 | 39 计算机、通信和其他电子设备制造业 | 40 | 其他 |
| 600036 | 招商银行 | J 金融业 | 66 货币金融服务 | 86 | 沪深300 |
| 601318 | 中国平安 | J 金融业 | 68 保险业 | 108 | 沪深300 |
| 600030 | 中信证券 | J 金融业 | 67 资本市场服务 | 85 | 沪深300 |
| 600941 | 中国移动 | I 信息传输、软件和信息技术服务业 | 63 电信、广播电视和卫星传输服务 | 105 | 沪深300 |
| 688111 | 金山办公 | I 信息传输、软件和信息技术服务业 | 65 软件和信息技术服务业 | 135 | 沪深300 |
| 601088 | 中国神华 | B 采矿业 | 06 煤炭开采和洗选业 | 106 | 沪深300 |
| 002594 | 比亚迪 | C 制造业 | 36 汽车制造业 | 31 | 沪深300 |
| 600276 | 恒瑞医药 | C 制造业 | 27 医药制造业 | 90 | 沪深300 |
| 300760 | 迈瑞医疗 | C 制造业 | 35 专用设备制造业 | 64 | 沪深300 |
| 002352 | 顺丰控股 | G 交通运输、仓储和邮政业 | 60 邮政业 | 25 | 沪深300 |
| 601888 | 中国中免 | L 租赁和商务服务业 | 72 商务服务业 | 111 | 沪深300 |
| 601668 | 中国建筑 | E 建筑业 | 48 土木工程建筑业 | 109 | 沪深300 |
| 002714 | 牧原股份 | A 农、林、牧、渔业 | 03 畜牧业 | 34 | 沪深300 |
| 600754 | 锦江酒店 | H 住宿和餐饮业 | 61 住宿业 | 100 | 中证500 |
| 300015 | 爱尔眼科 | Q 卫生和社会工作 | 84 卫生 | 43 | 沪深300 |

`config/classifications/` 两份 JSON 顶层 SHA-256 针对去掉该字段后的完整内容计算，采用 UTF-8、按键排序、保留中文、无额外空格的 JSON。各来源另存原件 SHA-256。`make verify` 核验快照、基准日、公司覆盖及已有本地原件的哈希。新增公司若漏配会逐项提示并暂列「未分类」或「其他」。

要从原件重做映射，单独安装 `xlrd==2.0.2`，将原始文件按快照 URL 保存至 `data/cache/classifications/`，分别命名为 `cap.pdf`、`000300.xls`、`000905.xls`、`000852.xls`，保留下载时的文件修改时间。运行 `PYTHONPATH=src python3 scripts/classifications.py` 可逐项复核。更新中上协期次时先更换脚本内的官方附件地址和期末日期。确认原件后加 `--write` 重建快照，复核差异后运行全量校验与构建。缓存不提交。

### 分片与离线验收

1. 运行 `make build`，再运行 `cd web && pnpm preview`。在新标签中打开终端打印的地址。开发者工具按 JSON 过滤，冷启动总览仅有清单和目录。进入 A 股后点万科 A，仅新增 `companies/000002.json`。切换执行年和公司页签不会重新请求该公司。
2. 在市场选择沪深300，行业弹层应列出制造业 4 家。其中电气机械和器材制造业 2 家，切换大类后表格和汇总同步更新。排名页按同一筛选范围重算名次。加入两家公司后进入对比，检查趋势与目标变化。
3. 按 ⌘K 搜索代码，观察本地命中。再输入“竣工”，核对按年索引与回车打开目标详情。离线打开根目录的 `饼多多.html`，断网重复以上操作，页面无需请求其他文件。
4. 用 `make build-offline ARGS='--codes 000002,600048 --out /tmp/精选.html'` 生成两家公司样本。检查顶部范围、参与计算家数、排名、检索及包外自选提示。验证保留行为时需使用同一个存储空间，部分浏览器会按文件路径隔离。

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
  - `target_shift`：跨年目标变化摘要、仍需关注的问题，以及前后两年计划的 PDF 原句对照
- 条目级字段（`items`）：
  - `id`：全局唯一编号（如 `000002-2024-01`）
  - `metric` / `target` / `actual`：经营指标、原定计划、披露实绩
  - `status`：严格受控的六类状态枚举
  - `plan_page` / `plan_quote` 与 `result_page` / `result_quote`：前后两年报的物理页码与原句

---

### 2.4 统一口径和复算

- 2022–2025 全部采用 2.0，保留条目 ID 和原件绑定。趋势图按执行年升序展示公司等权均值或单家公司 H/D，D 为零的年份断开。切换到计划状态可查看当年全部收录条目。
- 每条先读对应计划子句。`target_type` 分数值、可验事项和方向表述。中文分数、约数及远期数值计入，年份、基数、项目名和技术代号排除。没有数字时，能预先写出验收条件的归可验事项。混合条目按数值优先，仅判定注明的数值范围。
- 结构以条目为单位。`numeric_plan_rate` 为数值条数除以收录条数，包含未到期和细分计划。考核按独立项，总量优先，独立项显式填 `counts_in_summary=true`、`parent_id=null`，明细填 false 和同公司同年主项 ID。总量缺证也不改用分项，确保与争取并存只考核确保档。
- 有明确数值比较规则才填 `evaluation`，其他填 null。单项的 `kind` 取 scale、growth、range、reduction、rank。`operator` 支持 >=、>、<=、< 和 between。单值填 target_value，区间填 target_min 和 target_max。一般增长和出货区间按下沿，明确双限才按闭区间。约数 is_approx 按中心严格判，排名和压降看上限。unit 保留目标单位。is_expired 表示是否到期，未到期或缺同口径实绩时 actual_value 为空。
- 合并利润表本期金额按元换算为亿元，同比按两期原始金额复算。比例用原始分子与分母比较。融资成本的相对降幅按上年与本年利率之差除以上年利率计算，另核对年报披露的百分点变化。计划与实绩保留各自原文单位。
- 项目表以 table_header 和合计行锁定列及单位。分类明细按表头至合计页逐页提取持股比例后各列，在 page_sums 留下每页平方米合计，除以一万后与摘要核对。局部统计用 reference_area 留存并复算，不能替代全年实绩。补充引文同样核验 PDF 物理页。
- 独立产品目标并列时，group.parts 逐项复算并分别进入 H、D、Q。计划结构仅统计原条目一次，全达标、全未达标或部分兑现按各项结果生成。
- 跨年数值目标在原年标未到期并登记 due_year。年末余额削减目标在 maturity 留存起点及到期年引文，核对原年计划年报和到期年实绩年报后，以期初减期末复算。到期年单列，计入当年独立项，原年计划结构与状态不变。
- 仅自然零点、正目标、非负实绩的正向 scale 输出实绩除以目标，文字不封顶。其他仅展示差额，百分比之差为百分点。单项实绩齐全只判达标或未达标。部分兑现须有 partial_evidence，completed 引用已完成原句片段，page、quote 和 missed 指向另一项未完成的证据。
- Q 为到期且规则明确的独立数值项，D 为其中已判定数，H 为达标数。hit_rate = H/D，coverage_rate = D/Q，零分母为空。annual 按年导出所有 D > 0 公司的等权平均及覆盖家数，另列汇总 H/D 和全部条目六状态。达标率排名仅 D ≥ 2 参与，同率并列，同率内部按 D 降序、代码升序展示。
- 新账本抽取及重试只接受 v2，v1 文件锁定到整年迁移。已发布记录仍按公告版本保护。响应缓存指纹含 v2、系统提示、模型和完整输入，旧缓存不会套入 v2。模型不得提供进度或得分。

## 3. 六类状态判定口径（v2）

| 状态 | 归类 | 判定标准 | 是否强制要求实绩原句 |
| :--- | :--- | :--- | :---: |
| **达标** | 有结论 | 按相同标准比较，实际结果符合目标要求。 | 是 |
| **部分兑现** | 有结论 | 有证据表明，部分目标已完成，部分未完成。 | 是 |
| **未达标** | 有结论 | 实际结果未达到目标要求，即使差距较小也按原标准判断。 | 是 |
| **方向性计划** | 方向性 | 计划说明了方向，未列出可核对的完成标准。 | 否 |
| **待核实** | 证据不足 | 目标明确，现有证据不足以判断是否完成。 | 否 |
| **未到期** | 尚未到期 | 截至该年末，目标尚未到期。 | 否 |

状态表按条目说明结果。部分兑现不折算分数。只有独立数值项中的达标与未达标进入 D。展示顺序与标签来自 `STATUS_DEFINITIONS`。构建只导出 key、label、group、short_desc、description。抽取用原始键和 extraction_rule 生成提示词，调整界面说明不影响抽取缓存。账本中的「方向性」键保持不变，类型「数值、可验事项、方向表述」在页面分别显示为数值目标、具体事项、方向性计划。

### 3.1 页面统计和路由

- `companyStats` 返回本年账本统计，缺失时明确提示暂未收录。`groupStats` 始终返回集合统计，分别计算筛选命中、已收录、参与平均、可排名家数。公司平均达标率与按目标合计的 H/D 分行展示，计划完成情况按全部条目展示。趋势缺少结论的年份断线。
- 年度总览仅展示五家排名及三条目标变化，自选优先后按行业轮换。市场与达标率排名复用筛选和目录，先对命中全集计算统计与名次，再按每页 25 家展示。行业列表按其他筛选条件计数。未参与排名的公司折叠列出原因。
- Hash 查询参数 `year`、`industry`、`tier`、`q`、`sort`、`dir`、`page` 保留筛选与排序，`mode=shift` 切换到目标变化，`watch=1` 筛选本机自选。公司链接通过 `back` 保留来源，兼容原有路径年份。公司对比支持搜索和替换，最多四家。自选、最近访问和对比名单保存在本机。界面细节见 DESIGN.md 第 10 节。

---

## 4. 自动更新与复核

### 日常入口

1. 运行 `make sync-pilot-dry`。只下载、校验并切片，输出预估 Token 和人民币费用。加 `LIMIT=1` 只看第一家。免费模式仅使用本地缓存和巨潮公开服务。
2. 执行 `cp -n .env.example .env`，在项目根目录 `.env` 填入 `DEEPSEEK_API_KEY`。进程环境变量优先。默认官方地址 `https://api.deepseek.com` 下兼容旧名 `deepseek-chat`，实际调用 `deepseek-flash` 非思考模式。自定义地址按填写的模型原名发送。
3. 运行 `make sync-pilot LIMIT=1` 或 `make sync-pilot` 处理试点。先在临时目录合并名单，整批通过才发布。后续用 `make sync` 检查正式名单。可在 Make 命令后加 `ARGS=--dry-run`，也可加 `MAX_COST=5`（等价于 `--max-cost-rmb 5`）限制本次模型费用上限；超限时保留断点并返回退出码 2。慎用 `ARGS=--force`，它会重新付费抽取选中公司的全部年份；人工锁定或既有维护记录仍受保护，差异只写入候选目录，不会直接覆盖正式条目。
4. macOS 用 `make schedule-install` 安装用户级 `~/Library/LaunchAgents/com.bingduoduo.sync.plist`。每周日当地时间 09:00 在登录会话执行 `make sync`，输出追加至 `data/cache/sync.log`。安装时记录工具搜索路径，密钥从项目根目录加载。用 `make schedule-uninstall` 卸载。手动和定时同步共享文件锁。
5. 单独登记公司可运行 `PYTHONPATH=src python3 -m bingduoduo add-company 600519 --market A股`。程序核对巨潮在市 A 股、代码、机构 ID 和公告板块，按代码去重。批量登记用 `PYTHONPATH=src python3 -m bingduoduo add-pilot`。这两个命令立即写入注册表，未补齐数据前全量验收可能报缺失，请接着运行完整的 `make sync`。要求所有公司具备共同覆盖期的年报。

### 年报、抽取和发布

- 每次检查[巨潮](https://www.cninfo.com.cn/)公告至上海当天，保留原清单及旧版本哈希。按公司、报告期、披露日和公告 ID 排序，优先采用最新有效版。修订版独立留档。新报告期按公司逐步接入，所有公司齐备再推进共同覆盖年份。
- 计划按报告期处理。执行年 Y 的账本使用 Y−1 年报计划、已核验计划条目、Y 年报实绩和 Y 年报的下一年计划。物理页从封面 1 开始，每页前标注页号。计划优先保留经营目标，最多 1.6 万字。实绩保留财务摘要、经营回顾、产销量、项目进展等，最多 3 万字。未找到同口径数据应标待核实。
- 计划按单份公告 ID、账本按前后两份公告 ID 判断变化。已核验且版本未变则跳过。成功指纹写入 `data/cache/extract_state.json`。未被引擎登记的既有数据按人工记录保护，丢失缓存时也如此。中断后可复用 `data/cache/verified/` 的相同输入响应，复用仍须重新校验。
- 请求超时或限流等临时故障最多退避重试两次。模型输出先组装成正式结构，校验 Schema、年份、状态、计划和实绩原句、前后目标引文。只有忽略空白后在指定 PDF 页连续命中才通过。失败回传错误和原文，最多再修正两次。仍不通过则把历次输出和错误留在 `data/cache/review_queue/{kind}-{code}-{year}.json`。可核对原件、调整切片或换模型重跑。网络中断、密钥或余额错误直接停止，不发布半批数据。
- 暂存区全部通过 `verify`、站点数据导出与回读、TypeScript/Vite 构建和离线打包后，才逐路径原子切换并保留回退日志；详见下文「两阶段原子发布与崩溃恢复」。网页打包失败只影响暂存目录，修复前端环境后重新同步即可。引文通过只证明出处，不能自动保证摘要、统计口径、完成率或跨年解释正确。
- 估费采用 [DeepSeek 公开价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 的高峰未命中缓存口径，每百万输入/输出 Token 按 Flash 2/8 元、V4 Pro 9/27 元。其他模型沿用 Flash 参考价。免费模式按输入每字符约 1 Token、缺失计划预留 1500 Token，每次计划/对账分别预估输出 1500/2500 Token，不包含重试。实际运行汇总接口返回的 usage，最终以账单为准。

### 采集限速、重试与缓存校验

- 巨潮公告查询与 PDF 下载使用独立限速器 `QUERY_LIMIT`、`PDF_LIMIT`，按实际启动时间排程，避免多线程同时唤醒后集中发请求；PDF 下载另由 `DOWNLOAD_SLOTS` 限制最多 2 路并发。限速器、休眠与时钟均可注入，便于测试在虚拟时钟下确定性验证。
- `_retry` 只重试瞬态故障：HTTP 408、429 和 5xx，连接错误、超时、分块传输中断，以及带 EOF/reset/timed out/broken pipe 特征的临时 TLS 断连。429/503 的 `Retry-After` 支持秒数与 HTTP 日期格式，等待时间取 `Retry-After` 与指数退避加抖动 `2**attempt * (1 + jitter)` 的较大值，最多尝试 3 次。其余 4xx、证书校验失败、协议或本地校验错误立即失败。代码未关闭 TLS 校验；系统 Python 的 LibreSSL 提示只是环境警告。
- `discover_reports` 对空页、分页停滞与畸形响应做防呆：仅当首页返回空列表、`totalAnnouncement=0` 且 `hasMore=false` 时视为确实没有年报；其他空页、缺失布尔 `hasMore`、公告列表格式异常、整页 ID 均已出现（重复或停滞）以及超过 `max_pages`（默认 100）均显式报错。跨页部分重叠的公告 ID 会去重，同一 ID 元数据不一致时报错；标题、证券代码、机构 ID、公告年份范围、上市前年份与 PDF 路径格式都会被校验。
- `cache_report` 复用本地缓存前，要求侧车 JSON 的 URL 与 SHA-256、正式清单锁定哈希（若有）和文件实际哈希全部一致；侧车与锁定哈希冲突直接报错，不覆盖已有文件。下载先写入临时文件，检查 `%PDF-` 文件头、可解析页数不少于 10、封面含报告年份与公司代码或简称，并在存在锁定哈希时比对内容；任何一步失败都删除临时文件并返回错误记录，不替换原缓存。
- 同年同标题可能同时挂有摘要和全文。逐份核对后，仅在同年已有合格原件时才舍弃未锁定且身份不符的候选。下载失败、锁定版本异常和哈希冲突仍会中止发布。相同公司、年份和哈希的新增公告只保留一个，已有锁定公告全部保留。
- 文字层乱码导致无法自动核对封面时，先检查所有版本并查看 PDF 封面图像。仅将已复核原件的 SHA-256、公告 ID、公司、年份、总页数、封面身份及可读佐证页登记在 `config/pdf_identity_reviews.json`。采集和全量校验还会核对年报前部页眉及已审财务报表。哈希或身份不符仍会报错。登记只能用于留存原件，禁止将其送入模型或引用为计划及账本证据。
- 这类原件带 `text_issue`，年报原件页展示原因。切片索引明确留空并写入原因，受影响的当年和次年对账按 `无可核对计划` 说明限制。普通年报未找到正文或仅有标题时按采集失败处理。免费预演分别统计取得原件和进入估费的公司年度，预计预留额按当前提示、上年计划占位字节及重试上限计算，实际扣减预算按正式输入计算。

### 覆盖状态机与新股

- 公司年度覆盖固定为五态：`尚未上市`、`未披露`、`采集失败`、`无可核对计划`、`已对账`。新股按 `listed_date` 将上市前年份识别为 `尚未上市`，公告扫描、缺失判断和全量校验均据此排除；若上市前年份却出现年报或状态不一致，`verify` 会报错。
- 公告查询未发现该年度完整年报记为 `未披露`；查询、下载、切片或抽取失败记为 `采集失败`；有年报但无年度账本记为 `无可核对计划`；账本文件已收录该公司记为 `已对账`。所有覆盖记录必须带非空 `reason`，`verify` 会拒绝缺少原因、采集失败记录或与账本/上市日期冲突的覆盖。
- 模型返回空计划（`{"plans":[]}`）或空对账（`{"items":[]}`）时，必须单独附带具体的 `reason` 字段，不能带其他额外字段；缺少或为空白时校验失败并按失败批次隔离。覆盖状态与失败原因分别写入正式清单 `coverage` 字段和 `data/cache/coverage.json`，本批存在失败时写入 `data/cache/sync_failures.json`，返回退出码 1 且不发布。

### 阶段断点、引文约束与人工锁定

- 下载、章节切片等阶段结果按 `(code, year, stage, input_sha)` 落盘到 `data/cache/stages/{code}/{year}/{stage}/{input_sha}.json`，记录输入指纹与输出指纹。同一输入再次运行直接复用；输入指纹变化、输出被改动或阶段校验回调不通过会自动重跑。失败记录只写 `ok=false` 与错误信息供诊断，不会被当作空结果复用。每个公司年度独立落盘，单家某阶段失败不阻断同批其他公司推进，修复后重跑只补跑失败或变更项。
- 模型响应缓存位于 `data/cache/verified/{kind}-{code}-{year}/{digest}.json`（指纹包含规则版本、系统提示、模型、输入与哈希），复用时仍会重新执行结构与原文校验；三次修正仍不通过则留在 `data/cache/review_queue/` 并阻止本批发布。
- 每页上下文以 `=== PDF物理第 N 页 ===` 标注并归一化空白。引文必须落在本轮实际输入切片内：页码不在切片内、同页原句被截断在切片外，即使该页或原句存在于整本 PDF，也一律拒绝。相邻页纠偏只有当前后两页都位于输入切片内且原句在 PDF 原文完整命中时才允许；跨两页或切片外的相邻页不得借用。财务表按标题与结束标志裁剪，最多保留 8 页，保留各页单位、列头、括号负数和负号，不做金额替换；该规则按常见合并/母公司利润表与主营业务表版式设计，未穷举全市场版式。
- `Engine.protected` 对带 `locked` 标记、位于人工清单或没有被引擎摘要归属的既有记录整体保护。普通同步直接跳过受保护条目；`--force` 仍会重新抽取，但只把自动结果与人工版本的差异写入 `data/cache/candidates/{key}.json`（含 `current`、`proposed`、`ids`），不覆盖正式计划或账本。计划按公司年度、账本按公司年度整体保护。
- 同步开始时记录 `config/companies.json`、正式清单、章节索引及 `data/curated/plans`、`data/curated/ledgers` 的 SHA-256 快照；发布切换前再次比对，若同步期间这些正式数据被外部手动编辑，立即中止发布并提示重新同步，保留人工版本。

### 预算硬上限与退出码

- 命令行支持 `sync --max-cost-rmb <元>`（Make 中可写 `MAX_COST=5`）。每次同步运行使用独立额度，只校验非负有限金额。设置上限后，仅允许官方接口和已登记单价的模型（`deepseek-flash`、`deepseek-v4-flash`、`deepseek-v4-pro`，官方旧名 `deepseek-chat` 会转为 `deepseek-flash`）；未知计价模型或自定义接口带上限调用会直接拒绝，不发起请求。
- 每批调用前按最坏情况以微元预留：按单价（Flash 2/8 元、V4 Pro 9/27 元每百万 Token）、UTF-8 输入字节上界加包装余量、受限纠错上下文、8192 输出上限和最多 3 次修正尝试计算；预留不返还余量。累计预留超过上限时抛出 `BudgetExceeded`，在 `data/cache/budget_pause.json` 记录公司、年份、阶段、输入指纹、已预留微元和原因；`sync` 捕获后保留已完成断点、不发布本批并返回退出码 2。其他配置或运行错误由命令行映射为退出码 1。
- 单价来自项目维护的公开牌价，供应商调价后必须同步更新；当前未接入真实计费核验，最终费用以账单为准。免费估算模式不调用模型，仅按字符数和固定输出估算。

### 两阶段原子发布与崩溃恢复

- `sync._publish` 先在暂存目录运行全量 `verify`，失败直接返回 1；随后只复制构建所需前端源码和管道包到暂存区（不复制 `.env`、缓存或正式数据），导出分片并回读比对，依次执行 `tsc --noEmit`、`vite build`、离线打包，检查部署目录 `dist/index.html`、离线 HTML 非空以及所有部署分片与内存结果一致。构建期间正式数据与产物不被改动。
- 全部核验通过后，`publish.commit_paths` 先把每个路径的源、目标、目标是否存在及源文件 inode 写入事务日志 `data/cache/publish.json`，再逐路径切换：已有目标使用同文件系统原子重命名交换（macOS `renamex_np` 的 `RENAME_SWAP`、Linux `renameat2` 的 `RENAME_EXCHANGE`），不存在的目标使用 `os.replace`。这样读者不会遇到被移空的目录。
- 任一路径切换抛出异常时，按日志逆序检查目标 inode：已交换的旧目标换回或移回源路径，未处理的跳过，从而恢复原有数据与产物的字节级完整内容，并删除事务日志后重新抛出异常。若进程在切换中途硬中断留下 `publish.json`，下次持锁同步在开始工作前调用 `publish.recover`，依据 inode 判断哪些路径已完成并逆序回退到一致状态；存在未清理日志时禁止覆盖提交。
- 发布路径分散在多个目录，且没有跨路径的全局锁或单一快照：无锁读者在逐路径切换的极短瞬间可能看到新旧版本混合，需要强一致读取时应避开同步窗口或使用构建后的静态产物。原子交换要求源与目标位于同一文件系统，目前仅支持 macOS 与 Linux。

### 试点核实记录

2026-12-15 使用巨潮股票检索与历史公告逐家交叉核对，50 个公司年度共 54 份 PDF（含多版本）。下表链接指向各报告期最新版本。分类见[快照表](#分类快照)。

| 公司 | 2021 | 2022 | 2023 | 2024 | 2025 |
| --- | --- | --- | --- | --- | --- |
| 贵州茅台 | [PDF](https://static.cninfo.com.cn/finalpage/2022-03-31/1212755849.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-03-31/1216281757.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-03/1219506510.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-03/1222993920.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-17/1225114741.PDF) |
| 今世缘 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-16/1212941015.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-29/1216694799.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-30/1219917783.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-30/1223416277.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225245218.PDF) |
| 金种子酒 | [PDF](https://static.cninfo.com.cn/finalpage/2022-06-15/1213706916.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-28/1216661964.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-30/1219921926.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-29/1223383407.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225245578.PDF) |
| 宁德时代 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-22/1213027750.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-03-10/1216084559.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-03-16/1219313047.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-03-15/1222806982.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-03-10/1225002214.PDF) |
| 帝尔激光 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-27/1213134768.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-06-05/1216993848.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-26/1219825873.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-26/1223307342.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-03-31/1225055756.PDF) |
| 芯能科技 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-26/1213104873.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-03-16/1216128999.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-03-30/1219470105.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-25/1223278867.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-25/1225185631.PDF) |
| 隆基绿能 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-28/1213161635.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-07-13/1217282698.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-30/1219925312.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-05-07/1223477802.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225251647.PDF) |
| 立讯精密 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-28/1213171817.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-28/1216646576.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-25/1219799516.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-26/1223326862.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-15/1225104908.PDF) |
| 水晶光电 | [PDF](https://static.cninfo.com.cn/finalpage/2022-03-10/1212533829.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-12/1216377741.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-03-22/1219373237.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-10/1223043452.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-18/1225122418.PDF) |
| 五方光电 | [PDF](https://static.cninfo.com.cn/finalpage/2022-04-22/1213021550.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2023-04-20/1216478926.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2024-04-26/1219831084.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2025-04-26/1223306396.PDF) | [PDF](https://static.cninfo.com.cn/finalpage/2026-04-29/1225236106.PDF) |
