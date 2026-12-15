# 饼多多（Bingduoduo）—— A 股年报经营计划跨年追踪

把上市公司每年年报里「画的饼」（经营计划）和下一年年报里「交的卷」（实际进展）拉到同一张台面上逐条对账，每一条结论都精确锚定公开年报 PDF 原文与页码。

当前试点覆盖 **房地产开发行业 5 家公司**（万科A、保利发展、招商蛇口、新城控股、滨江集团）：
- **27 份** 2021–2025 年公开年报原件（含修订版本，巨潮来源 + SHA-256 锁定）
- **81 条** 2021–2025 历年经营计划清单
- **180 条** 2022–2025 连续四个执行年度的逐项兑现对账与跨年目标变化分析

---

## 双击打开离线版

在访达中双击项目根目录的 **饼多多.html**，用 Chrome 或 Safari 打开即可。重启电脑后也无需打开终端或启动服务器。这个文件可以单独复制，断网时仍能搜索、对比和查看年报引文。打开巨潮的完整 PDF 需要联网。

自选和对比名单保存在当前浏览器中。如果浏览器禁止本地存储，名单只在本次打开期间有效。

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
├── config/companies.json       # 公司与行业配置
├── data/
│   ├── manifest/reports.json   # 锁定的 27 份年报原件清单（URL + SHA-256）
│   ├── curated/plans/          # 按公司拆分的 2021–2025 历年经营计划（5 份）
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
| `make verify` | 全量 QA 质检：校验配置、27 份 PDF 哈希、81 条计划原句、180 条四年对账原句与万科完成率复算 |
| `make test` | 运行 `tests/` 下的 Python 自动化单元测试 |
| `make build-data` | 先跑全量校验，再生成前端数据包 `web/src/data/site-data.json` |
| `make dev` | 刷新数据包并启动 Vite 本地开发服务器预览网页 |
| `make build` | 校验数据和前端类型，生成离线版 `饼多多.html` 和部署版 `web/dist/`（可部署至 Vercel / Cloudflare Pages / GitHub Pages） |
| `make collect-locked` | 按 `data/manifest/reports.json` 复现或校验本地 PDF 缓存 |
| `make sections` | 重新定位各份 PDF 中的未来发展展望与经营计划章节 |

更详细的架构说明、六类状态判定口径以及如何扩充 2022/2023/2025 多年份或新行业，请参阅 [docs/architecture.md](docs/architecture.md)。
