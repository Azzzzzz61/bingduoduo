"""阶段 A 核心冒烟。合成文档和模拟回包只在临时目录使用。"""

from __future__ import annotations

import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import Mock, patch

from jsonschema import ValidationError

from bingduoduo import extract
from bingduoduo.cli import build_parser
from bingduoduo.config import CompanyConfig, load_json, save_json
from bingduoduo.extract import BudgetExceeded, Engine, Row, extract_ledger_for_company_year
from bingduoduo.schemas import DEFERRED_SUMMARY, routed_type, validate_ledger_file
from bingduoduo.sync import _process
from bingduoduo.transport import RateGate, Scheduler


def response(data: Row) -> Mock:
    resp = Mock(status_code=200)
    resp.json.return_value = dict(
        usage=dict(prompt_tokens=10, completion_tokens=5, prompt_cache_hit_tokens=6, prompt_cache_miss_tokens=4),
        choices=[dict(message=dict(content=json.dumps(data, ensure_ascii=False)), finish_reason="stop")],
    )
    return resp


class CorePipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(extract, "deepseek_settings", return_value={
            "DEEPSEEK_MODEL": "deepseek-flash", "DEEPSEEK_API_KEY": "模拟密钥",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
        }))
        self.post = stack.enter_context(patch.object(extract.requests, "post"))
        self.engine = self.new_engine()
        self.before = dict(code="000001", year=2023, announcement_id="11", sha256="a")
        self.after = dict(code="000001", year=2024, announcement_id="12", sha256="b")
        self.sources = ["开工建设甲项目", "持续完善服务体系", "完成乙项目验收"]
        self.plans = [dict(topic=f"主题{i}", plan_summary=text, source_page=1, source_quote=text,
                           report_id="11", report_year=2023, planning_year=2024,
                           target_type="方向表述" if i == 1 else "可验事项")
                      for i, text in enumerate(self.sources)]
        self.shift = dict(topic="项目", summary="计划摘录", question="验收条件？", before_page=1,
                          before_quote=self.sources[0], next_page=1, next_quote="完善流程")
        before, after = "。".join(self.sources), "完善流程。已经开工。通过验收"
        stack.enter_context(patch.object(extract, "build_plan_context", side_effect=lambda r:
                                        "=== PDF物理第 1 页 ===\n" + (before if r == self.before else after)))
        stack.enter_context(patch.object(extract, "build_result_context",
                                        return_value="=== PDF物理第 1 页 ===\n" + after))
        self.main = threading.get_ident()

        def document(report: Row) -> Any:
            self.assertEqual(threading.get_ident(), self.main)
            page = Mock()
            page.get_text.return_value = before if report == self.before else after
            return nullcontext([page])

        stack.enter_context(patch.object(extract, "_open", side_effect=document))

    def new_engine(self, **kwargs: Any) -> Engine:
        return Engine(cache=self.root, plans=self.root / "plans", ledgers=self.root / "ledgers", **kwargs)

    def ledger(self, plans: list[Row]) -> None:
        extract_ledger_for_company_year(self.engine, self.before, self.after, plans)

    def test_pure_directional_checkpoint_and_contract(self) -> None:
        self.ledger(self.plans[1:2])
        ledger = load_json(self.engine.ledgers / "2024.json")
        item = ledger["companies"][0]["items"][0]
        self.assertEqual((item["actual"], item["result_page"], item["result_quote"]),
                         (DEFERRED_SUMMARY, None, ""))
        self.assertTrue(list((self.root / "verified/ledger-000001-2024").glob("*.json")))
        self.ledger(self.plans[1:2])
        self.assertEqual(self.engine.skipped, 1)
        self.post.assert_not_called()
        for status in ("达标", "未达标", "部分兑现", "待核实"):
            item["status"] = status
            with self.assertRaises((ValidationError, ValueError)):
                validate_ledger_file(ledger)

    def test_routing_preserves_source_and_blocks_directional_status(self) -> None:
        plan = dict(self.plans[0], target_type="方向表述")
        item = dict(id="000001-2024-01", metric="项目", target=self.sources[0], actual="无验收证据",
                    status="方向性", target_type="可验事项", counts_in_summary=True, parent_id=None,
                    evaluation=None, result_page=None, result_quote=None)
        self.post.return_value = response(dict(items=[item], target_shift=self.shift))
        self.ledger([plan])
        self.assertEqual(plan["target_type"], "方向表述")
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(self.engine.isolated, 1)
        review = load_json(self.root / "review_queue/ledger-000001-2024.json")
        self.assertIn("分型冲突", review["attempts"][0]["error"])
        self.assertFalse(self.engine.ledgers.exists())

    def test_mixed_retry_only_one_id(self) -> None:
        def item(i: int, text: str) -> Row:
            return dict(id=f"000001-2024-0{i}", metric="项目", target=self.sources[i-1], actual=text,
                        status="达标", target_type="可验事项", counts_in_summary=True, parent_id=None,
                        evaluation=None, result_page=1, result_quote=text)
        first = dict(items=[item(1, "已经开工"), item(3, "完成验收")], target_shift=self.shift)
        self.post.side_effect = [response(first), response(dict(items=[item(3, "通过验收")]))]
        self.ledger(self.plans)
        self.assertEqual(self.engine.repaired, 1)
        calls = [json.dumps(c.kwargs["json"], ensure_ascii=False) for c in self.post.call_args_list]
        self.assertNotIn("000001-2024-02", calls[0])
        self.assertNotIn(self.sources[1], calls[0])
        self.assertNotIn("000001-2024-01", calls[1])
        self.assertIn("000001-2024-03", calls[1])
        self.assertIn("未命中", calls[1])
        items = load_json(self.engine.ledgers / "2024.json")["companies"][0]["items"]
        self.assertEqual([i["status"] for i in items], ["达标", "方向性", "达标"])
        self.assertEqual([i["plan_quote"] for i in items], self.sources)

    def test_repeat_and_review(self) -> None:
        self.post.return_value = response({"items": [dict(id="错序")], "target_shift": self.shift})
        self.ledger(self.plans)
        self.engine.summary()
        self.assertEqual(self.post.call_count, 2)
        self.assertIn("ORDER", (self.root / "review_pack.md").read_text())
        self.assertEqual(self.engine.isolated, 1)
        self.assertFalse(self.engine.ledgers.exists())

    def test_quantitative_fallback_and_cli(self) -> None:
        for text in ("营收增长１２％", "力争实现两位数增长", "新增一百家门店", "产能达到五万吨", "建成投产"):
            self.assertNotEqual(routed_type(dict(source_quote=text, target_type="方向表述")), "方向表述")
        self.assertIsNone(routed_type(dict(source_quote="旧计划")))
        args = build_parser().parse_args(["sync", "--workers", "2", "--full-ledger"])
        self.assertEqual((args.workers, args.core_only_ledger), (2, False))
        for workers in (0, 11):
            with self.assertRaises(ValueError):
                self.new_engine(max_workers=workers)

    def test_scheduler_and_sanitized_telemetry(self) -> None:
        barrier = threading.Barrier(2)
        threads = set()
        accepted = []

        def send(*args: Any, **kwargs: Any) -> Mock:
            threads.add(threading.get_ident())
            barrier.wait(timeout=5)
            return response(dict(ok=True))

        self.post.side_effect = send
        scheduler = self.engine.scheduler = Scheduler(2, self.engine.gate)
        try:
            for year in range(2021, 2025):
                self.engine.schedule(lambda _: accepted.append(threading.get_ident()),
                                     "plan", "000001", year, ["1"], "模拟提示", dict)
        finally:
            scheduler.close()
        self.assertEqual(len(threads), 2)
        self.assertNotIn(self.main, threads)
        self.assertEqual(accepted, [self.main] * 4)
        raw = (self.root / "telemetry" / f"{self.engine.run_id}.jsonl").read_text()
        self.assertNotIn("模拟", raw)
        self.assertEqual([json.loads(x)["estimated_micro"] for x in raw.splitlines()], [60]*4)
        self.assertEqual((self.engine.cache_hits, self.engine.cache_misses), (24, 16))

    def test_budget_and_backoff(self) -> None:
        amount = self.engine._reservation_micro("预算")
        engine = self.new_engine(max_cost_rmb=f"{amount/1e6:.6f}")

        def reserve(_: int) -> bool:
            try:
                engine.reserve("预算")
                return True
            except BudgetExceeded:
                return False

        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(sum(pool.map(reserve, range(12))), 1)
        self.assertEqual(engine.reserved_micro, amount)
        now = [0.0]
        gate = RateGate(2, 100, lambda: now[0], lambda t: now.__setitem__(0, now[0]+t), lambda: 0)
        gate.acquire(100)
        gate.acquire(50)
        self.assertEqual(now[0], 30)
        gate.backoff(0, 45)
        gate.acquire(50)
        self.assertEqual(now[0], 75)

    def test_plan_isolation_only_blocks_dependent_ledger(self) -> None:
        reports = [dict(self.before, year=year, title="测试年报", announcement_id=str(year))
                   for year in range(2021, 2025)]
        self.engine.reviews.add("plan-000001-2022")
        with patch("bingduoduo.sync.extract_plans_for_company", return_value=[]), \
                patch("bingduoduo.sync.extract_ledger_for_company_year") as ledger:
            _process(self.engine, CompanyConfig("000001", "测试", "示例", "szse", "A股"), reports)
        self.assertEqual([c.args[2]["year"] for c in ledger.call_args_list], [2022, 2024])

    def test_http_retry_after_and_single_reservation(self) -> None:
        now = [0.0]
        engine = self.new_engine(max_cost_rmb="3", clock=lambda: now[0], jitter=lambda: 0.25,
                                 sleep=lambda delay: now.__setitem__(0, now[0] + delay))
        self.post.side_effect = [Mock(status_code=429, headers={"Retry-After": "6"}), response(dict(ok=True))]
        engine.batch("plan", "000001", 2023, ["11"], "模拟提示", dict)
        self.assertEqual(now[0], 6.25)
        events = [json.loads(x) for x in (self.root / "telemetry" / f"{engine.run_id}.jsonl").read_text().splitlines()]
        self.assertEqual([x["error_code"] for x in events], ["HTTP_429", ""])
        self.assertEqual([x["reserved_micro"] for x in events], [engine.reserved_micro, 0])
        self.assertIsNone(events[0]["estimated_micro"])

    def test_backfill_preserves_published_version_and_ledger(self) -> None:
        company = CompanyConfig("000001", "测试", "示例", "szse", "A股")
        plans = [dict(p, target_type_source="backfill") for p in self.plans]
        save_json(self.engine.plans / "000001.json", dict(
            schema_version="1.0", company=dict(code=company.code, name=company.name), plans=plans))
        self.engine.published = {"11": "a", "12": "b", "13": "c"}
        revision = dict(self.before, announcement_id="13", sha256="c")
        self.assertEqual(extract.extract_plans_for_company(self.engine, company, [revision]), plans)
        existing = dict(code=company.code, plan_report_id="11", result_report_id="12", items=[])
        save_json(self.engine.ledgers / "2024.json", dict(
            schema_version="2.0", execution_year=2024, companies=[existing]))
        self.engine.state["owned"] = {"ledger-000001-2024": extract._digest(existing)}
        self.ledger(plans)
        self.assertEqual(self.engine.skipped, 2)
        self.post.assert_not_called()

    def test_model_cannot_mark_backfill(self) -> None:
        company = CompanyConfig("000001", "测试", "示例", "szse", "A股")
        self.post.return_value = response({"plans": [dict(self.plans[1], target_type_source="backfill")]})
        self.assertEqual(extract.extract_plans_for_company(self.engine, company, [self.before]), [])
        self.assertEqual(self.engine.isolated, 1)
        self.assertFalse((self.engine.plans / "000001.json").exists())

    def test_published_manual_version_and_new_revision(self) -> None:
        company = CompanyConfig("000001", "测试", "示例", "szse", "A股")
        current = dict(self.plans[0])
        del current["target_type"]
        save_json(self.engine.plans / "000001.json", dict(
            schema_version="1.0", company=dict(code=company.code, name=company.name), plans=[current]))
        self.engine.published = {"11": "a", "13": "c"}
        revision = dict(self.before, announcement_id="13", sha256="c")
        self.assertEqual(extract.extract_plans_for_company(self.engine, company, [revision]), [current])
        self.post.assert_not_called()
        self.post.return_value = response({"plans": [], "reason": "模拟空计划"})
        extract.extract_plans_for_company(self.engine, company, [dict(revision, announcement_id="14")])
        self.post.assert_called_once()
        self.assertTrue((self.root / "candidates/plan-000001-2023.json").exists())
