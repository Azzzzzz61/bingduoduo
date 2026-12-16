PYTHON ?= python3
PYTHONPATH := src

.PHONY: help collect collect-locked sections verify build-data web-install dev build-web build build-offline test

help:
	@echo "饼多多 常用一键命令："
	@echo "  make verify         全量 QA 校验（30 家公司、155 份 PDF 哈希、1338 条计划与 1145 条四年对账原句）"
	@echo "  make build-data     校验并生成前端数据包 web/public/data"
	@echo "  make dev            更新数据并启动本地前端预览（自动打开浏览器访问 http://localhost:5173）"
	@echo "  make build          校验数据与前端类型，生成 web/dist/ 和离线版饼多多.html"
	@echo "  make build-offline  生成离线包，可传 ARGS='--sector 制造业 --out /tmp/制造业.html'"
	@echo "  make test           运行 Python 自动化单元测试"
	@echo "  make collect-locked 按锁定清单补下或校验本地 PDF 缓存"
	@echo "  make sections       重新提取年报展望与经营计划章节索引"
	@echo "  make sync-pilot-dry 免费下载试点年报并估费（可加 LIMIT=1、MAX_COST=5）"
	@echo "  make sync-pilot     同步试点公司，核验后发布（可加 LIMIT=1、MAX_COST=5）"
	@echo "  make sync           增量更新已登记公司（可加 MAX_COST=5）"
	@echo "  MAX_COST=5          单次同步的模型费用上限（元），超限保留断点并返回退出码 2"
	@echo "  make schedule-install / schedule-uninstall  开启或关闭周日巡检"

collect-locked:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo collect --locked

collect:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo collect --refresh

sections:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo sections

verify:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo verify

build-data:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo build

web-install:
	cd web && pnpm install

dev: build-data
	cd web && pnpm dev

build-web:
	cd web && pnpm build

build-offline: build-data
	PYTHON="$(PYTHON)" node web/build-offline.mjs $(ARGS)

build: build-data
	$(MAKE) build-web
	PYTHON="$(PYTHON)" node web/build-offline.mjs

test:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest discover -s tests -v

.PHONY: sync sync-pilot sync-pilot-dry schedule-install schedule-uninstall
sync sync-pilot sync-pilot-dry:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo sync $(if $(findstring pilot,$@),--pilot) $(if $(findstring dry,$@),--dry-run) $(if $(LIMIT),--limit $(LIMIT)) $(if $(MAX_COST),--max-cost-rmb $(MAX_COST)) $(ARGS)

schedule-install:
	bash scripts/install_launchd.sh

schedule-uninstall:
	bash scripts/uninstall_launchd.sh
