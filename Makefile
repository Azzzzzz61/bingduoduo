PYTHON ?= python3
PYTHONPATH := src
AGENT_DIR ?= data/cache/agent_batch

.PHONY: help collect collect-locked sections verify cache-gc-dry cache-gc build-data web-install dev build-web build build-offline test test-fast

help:
	@echo "饼多多 常用一键命令："
	@echo "  make verify           全量 QA 校验（已登记公司、锁定原件哈希、历年计划与跨年对账原句，支持 ARGS='--workers N'）"
	@echo "  make cache-gc-dry     演练模式扫描未被引用的孤儿 PDF、sidecar 与孤儿切片（0 删除）"
	@echo "  make cache-gc         安全清理孤儿 PDF、sidecar 与孤儿切片（保留全部锁定 PDF 与历史批跑目录）"
	@echo "  make build-data       校验并生成前端数据包 web/public/data"
	@echo "  make dev              更新数据并启动本地前端预览（自动打开浏览器访问 http://localhost:5173）"
	@echo "  make build            校验数据与前端类型，生成 web/dist/ 和离线版饼多多.html"
	@echo "  make build-offline    生成离线包，可传 ARGS='--sector 制造业 --out /tmp/制造业.html'"
	@echo "  make test-fast        运行不依赖重型本地 PDF 缓存的快速逻辑单测"
	@echo "  make test             运行全部 Python 自动化单元测试（含全量 PDF 核验）"
	@echo "  make collect-locked   按锁定清单补下或校验本地 PDF 缓存"
	@echo "  make sections         重新提取年报展望与经营计划章节索引"
	@echo "  make sync-pilot-dry   免费门禁：下载试点年报、切片体检与估算（零模型调用）"
	@echo "  make sync-pilot-agent 本地 Antigravity 代理抽取模式（默认 AGENT_DIR=data/cache/agent_batch，零 API 现金）"
	@echo "  make sync-agent       对已登记公司运行本地代理抽取模式"
	@echo "  make sync-pilot       DeepSeek API 备用通道：并发同步试点公司，整批核验后原子发布（默认核心优先）"
	@echo "  make sync             DeepSeek API 备用通道：增量更新已登记公司（默认核心优先，仅逐条核对硬目标）"
	@echo "  ARGS='--full-ledger'  全量模式，逐条核对全部计划；与默认核心优先模式互斥"
	@echo "  WORKERS=5             API 备用通道模型并发数（1–10，默认 5），勿在 ARGS 中重复写 --workers"
	@echo "  MAX_COST=5            API 备用通道费用上限（元），超限保留断点并返回退出码 2"
	@echo "  make schedule-install / schedule-uninstall  开启或关闭周日巡检"

collect-locked:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo collect --locked

collect:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo collect --refresh

sections:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo sections

verify:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo verify $(ARGS)

cache-gc-dry:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo cache-gc

cache-gc:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo cache-gc --apply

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

FAST_TESTS := \
	tests/test_routing.py \
	tests/test_routed_type_precision.py \
	tests/test_hardening.py \
	tests/test_core_pipeline.py \
	tests/test_agent_batch.py \
	tests/test_shards.py \
	tests/test_fast_pipeline.py \
	tests/test_m3_fault_injection.py \
	tests/test_batch3_gate.py \
	tests/test_batch5_gate.py \
	tests/test_batch6_gate.py \
	tests/test_batch7_gate.py \
	tests/test_p2_hardening.py

test-fast:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest -v $(FAST_TESTS)

test:
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m unittest discover -s tests -v

.PHONY: sync sync-pilot sync-pilot-dry sync-agent sync-pilot-agent schedule-install schedule-uninstall
sync sync-pilot sync-pilot-dry sync-agent sync-pilot-agent:
	@if [ -n "$(WORKERS)" ] && echo " $(ARGS) " | grep -q -- " --workers "; then \
		echo "错误：WORKERS 与 ARGS 中的 --workers 不能同时设置" >&2; exit 1; fi
	PYTHONPATH=$(PYTHONPATH) $(PYTHON) -m bingduoduo sync $(if $(findstring pilot,$@),--pilot) $(if $(findstring dry,$@),--dry-run) $(if $(findstring agent,$@),--agent-dir $(AGENT_DIR)) $(if $(LIMIT),--limit $(LIMIT)) $(if $(MAX_COST),--max-cost-rmb $(MAX_COST)) $(if $(WORKERS),--workers $(WORKERS)) $(ARGS)

schedule-install:
	bash scripts/install_launchd.sh

schedule-uninstall:
	bash scripts/uninstall_launchd.sh
