# 饼多多（Bingduoduo）—— A 股年报经营计划跨年追踪

把上市公司每年年报里「画的饼」（经营计划）和下一年年报里「交的卷」（实际进展）拉到同一张台面上逐条对账，每一条结论都精确锚定公开年报 PDF 原文与页码。

当前覆盖 **15 家公司**，按中上协 2026 年上半年分类覆盖 3 个门类、6 个大类。指数分组采用 2026-12-15 中证宽基成分，详见[分类表与来源](docs/architecture.md#分类快照)。

- **81 份** 2021–2025 年公开年报原件（含修订版本，巨潮来源 + SHA-256 锁定）
- **605 条** 2021–2025 历年经营计划
- **586 条** 2022–2025 年度对账，四个执行年统一采用 v2。总览按有核验结果的公司等权计算，榜单只纳入至少核验两项数值目标的公司。

---

## 双击打开离线版

在访达中双击项目根目录的 **饼多多.html**，用 Chrome 或 Safari 打开即可。重启电脑后也无需打开终端或启动服务器。这个文件可以单独复制，断网时仍能搜索、对比和查看年报引文。打开巨潮的完整 PDF 需要联网。

自选和对比名单保存在当前浏览器中。如果浏览器禁止本地存储，名单只在本次打开期间有效。

## 生成离线精选包

安装开发依赖和年报缓存后，在项目根目录执行以下命令。门类、大类、指数和代码列表可单用或取交集，默认输出到 `饼多多精选.html`。不传筛选条件时输出全量的 `饼多多.html`。

```sh
make build-offline ARGS='--sector 制造业 --industry 电气机械和器材制造业 --tier 沪深300 --out /tmp/制造业.html'
node web/build-offline.mjs --codes 000002,600048 --out /tmp/两家公司.html
```

直接运行 Node 命令会复用现有分片。包内统计、排名、目标变化和检索均限定在所选公司内。浏览器可能按文件隔离本机存储。若已有包外自选或对比，公司代码会保留。

## 免费估算，再试一家公司

先按下文装好依赖。新名单放在 [试点清单](config/pilot_companies.json)，共 10 家公司。免费试跑会联网下载巨潮年报、检查 PDF 和切片，不需要密钥，也不会改变正式名单或离线网页。

```sh
make sync-pilot-dry
cp -n .env.example .env
open -e .env
```

在打开的文件里把密钥填到 `DEEPSEEK_API_KEY=` 后面，保存。不要把密钥发到聊天或提交到 Git。进程环境变量优先于根目录的 `.env`。官方地址会把示例中的旧名 `deepseek-chat` 转成当前的 `deepseek-flash`，也可以直接填新名。切换服务地址会把密钥和年报切片发往该地址，请只用可信服务。

```sh
make sync-pilot LIMIT=1  # 首次只处理贵州茅台，会调用付费接口
make sync-pilot          # 处理全部试点，已成功且版本相同的跳过
make sync                # 之后只需这个命令，巡检所有已登记公司
```

构建完成后，重新打开根目录的 **饼多多.html**。第一次试一家时，点「A 股」→「制造业」→「酒、饮料和精制茶制造业」应看到贵州茅台。全部通过后，点「其他」→「计算机、通信和其他电子设备制造业」应看到五方光电。打开公司年度对账，点一项目标，对照检视器里的年报链接和物理页原句。机器核验能确认引文位置，指标是否同口径、模型判断是否合理仍值得抽查。

- 只预估一家可用 `make sync-pilot-dry LIMIT=1`。分批时优先处理还没有计划的公司。也可用 `PYTHONPATH=src python3 -m bingduoduo sync --pilot --dry-run --limit 1`。
- 失败看 `data/cache/review_queue/`。有条目隔离时本批不发布，重新执行可复用已验证批次。不要直接复制模型回复到正式数据里。
- `make schedule-install` 开启 macOS 用户级每周日 09:00 巡检，日志在 `data/cache/sync.log`。请先配置根目录 `.env`，后台不会继承终端里临时设置的密钥。登录后运行，有新增抽取时会产生费用。用 `make schedule-uninstall` 关闭，保留日志和缓存。默认没有安装。

详见[自动更新、估价与复核](docs/architecture.md#4-自动更新与复核)。

## 开发与构建

环境要求：Python 3.9+、Node.js 20+、`pnpm`。

```sh
# 1. 全量校验数据、PDF 哈希与所有原文引用
make verify

# 2. 导出最新数据并启动本地「饼多多」前端预览（浏览器打开 http://localhost:5173）
make dev

# 3. 同时刷新根目录的饼多多.html 和部署版 web/dist/
make build
```

如果是首次在新机器上克隆仓库，请先安装依赖并按锁定清单下载年报原件：

```sh
python3 -m pip install -r requirements.txt
make web-install
make collect-locked
make sections
```

---

## 目录一览

```text
├── config/companies.json       # 公司身份配置
├── config/classifications/     # 中上协行业和中证指数锁定快照
├── data/
│   ├── manifest/reports.json   # 锁定的 81 份年报原件清单（URL + SHA-256）
│   ├── curated/plans/          # 按公司拆分的 2021–2025 历年经营计划（15 份）
│   ├── curated/ledgers/        # 按执行年份组织的年度对账账本（2022–2025 四年完整覆盖）
│   ├── processed/sections.json # 年报展望/计划章节页码索引
│   └── cache/                  # [Git 忽略] 本地 PDF 原件与切片缓存
├── src/bingduoduo/             # Python 数据管道包（collect / sections / verify / build）
├── tests/                      # Python 自动化测试（make test）
├── web/                        # 「饼多多」Web 前端（Vite + React + TypeScript）
├── docs/architecture.md        # 详细架构说明、状态口径与扩充指南
├── AGENTS.md                   # Antigravity 项目协作规范与数据零幻觉红线
└── Makefile                    # 统一一键命令入口
```

---

## 常用命令参考

运行 `make help` 查看全部命令：

| 命令 | 用途 |
| :--- | :--- |
| `make verify` | 全量 QA 质检：校验配置、81 份 PDF 哈希、605 条计划原句、586 条四年对账原句与万科完成率复算 |
| `make test` | 运行 `tests/` 下的 Python 自动化单元测试 |
| `make build-data` | 先跑全量校验，再生成前端分片 `web/public/data/` |
| `make dev` | 刷新数据包并启动 Vite 本地开发服务器预览网页 |
| `make build` | 校验数据和前端类型，生成离线版 `饼多多.html` 和部署版 `web/dist/`（可部署至 Vercel / Cloudflare Pages / GitHub Pages） |
| `make collect-locked` | 按 `data/manifest/reports.json` 复现或校验本地 PDF 缓存 |
| `make sections` | 重新定位各份 PDF 中的未来发展展望与经营计划章节 |

更详细的架构说明、六类状态判定口径以及如何扩充新年份或新行业，请参阅 [docs/architecture.md](docs/architecture.md)。
