"""阶段 B：核心优先对账、有界并发、复核包与回放的离线单元测试。

全部用例在临时目录中运行，使用合成 PDF、模拟回包与注入时钟，
不访问公网、不调用真实模型接口，也不写入正式数据目录。
"""

from __future__ import annotations

import io
import json
import re
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext, redirect_stdout
from decimal import Decimal
from email.utils import formatdate
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import fitz
from jsonschema import ValidationError

from bingduoduo import extract, publish, review, sync, transport
from bingduoduo.cli import build_parser
from bingduoduo.collect import TEXT_ISSUE
from bingduoduo.config import (
    CompanyConfig,
    compute_sha256,
    load_json,
    save_json,
)
from bingduoduo.extract import (
    BudgetExceeded,
    Engine,
    Row,
    extract_ledger_for_company_year,
    extract_plans_for_company,
)
from bingduoduo.schemas import (
    DEFERRED_SUMMARY,
    routed_type,
    validate_ledger_file,
    validate_plan_file,
)
from bingduoduo.sync import _health
from bingduoduo.transport import RateGate, Reply, Scheduler


def api_response(data: Row, *, usage: Row | None = None, status: int = 200,
                 headers: dict[str, str] | None = None) -> Mock:
    response = Mock(status_code=status)
    if status >= 300:
        response.headers = headers or {}
        return response
    if usage is None:
        usage = dict(prompt_tokens=10, completion_tokens=5,
                     prompt_cache_hit_tokens=6, prompt_cache_miss_tokens=4)
    response.json.return_value = {
        "usage": usage,
        "choices": [{
            "message": {"content": json.dumps(data, ensure_ascii=False)},
            "finish_reason": "stop",
        }],
    }
    return response


def write_pdf(path: Path, pages: list[Any]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for lines in pages:
        if isinstance(lines, str):
            lines = [lines]
        page = doc.new_page()
        y = 72
        for line in lines:
            page.insert_text((72, y), line, fontname="china-s", fontsize=11)
            y += 18
    doc.save(str(path))
    doc.close()
    return path


def tree_state(paths: list[Path]) -> dict[str, Any]:
    state: dict[str, Any] = {}
    for path in paths:
        path = Path(path)
        if path.is_file():
            state[str(path)] = compute_sha256(path)
        elif path.is_dir():
            state[str(path)] = {
                item.relative_to(path).as_posix(): compute_sha256(item)
                for item in sorted(path.rglob("*")) if item.is_file()
            }
        else:
            state[str(path)] = None
    return state


class PipelineTestBase(unittest.TestCase):
    """公共夹具：临时缓存、注入时钟与模拟 DeepSeek 配置。"""

    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.stack = stack
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        self.settings = {
            "DEEPSEEK_MODEL": "deepseek-flash",
            "DEEPSEEK_API_KEY": "sk-离线模拟密钥-不可泄露",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
        }
        stack.enter_context(patch.object(extract, "deepseek_settings", return_value=self.settings))
        self.post = stack.enter_context(patch.object(extract.requests, "post"))
        self.main = threading.get_ident()
        self.before = dict(code="000001", company="测试公司", year=2023,
                           announcement_id="11", sha256="a", title="测试公司2023年年度报告",
                           disclosure_date="2024-03-01", url="https://example.com/11.pdf")
        self.after = dict(code="000001", company="测试公司", year=2024,
                          announcement_id="12", sha256="b", title="测试公司2024年年度报告",
                          disclosure_date="2025-03-01", url="https://example.com/12.pdf")
        self.engine = self.new_engine()

    def new_engine(self, **kwargs: Any) -> Engine:
        kwargs.setdefault("cache", self.root)
        kwargs.setdefault("plans", self.root / "plans")
        kwargs.setdefault("ledgers", self.root / "ledgers")
        return Engine(**kwargs)

    def plan(self, index: int, text: str, target_type: str | None = None,
             report_id: str = "11", report_year: int = 2023,
             planning_year: int = 2024) -> Row:
        row: Row = dict(topic=f"主题{index}", plan_summary=text, source_page=1,
                        source_quote=text, report_id=report_id, report_year=report_year,
                        planning_year=planning_year)
        if target_type is not None:
            row["target_type"] = target_type
        return row

    def use_contexts(self, plan_texts: dict[str, str], result_texts: dict[str, str]) -> None:
        """按公告 ID 注入计划/实绩上下文；页面回读必须在主线程发生。"""
        def plan_context(report: Row) -> str:
            return "=== PDF物理第 1 页 ===\n" + plan_texts[report["announcement_id"]]

        def result_context(report: Row, **kwargs: Any) -> str:
            return "=== PDF物理第 1 页 ===\n" + result_texts.get(report["announcement_id"], "")

        def document(report: Row) -> Any:
            self.assertEqual(threading.get_ident(), self.main)
            rid = report["announcement_id"]
            text = "\n".join(part for part in (plan_texts.get(rid), result_texts.get(rid)) if part)
            page = Mock()
            page.get_text.return_value = text
            return nullcontext([page])

        self.stack.enter_context(patch.object(extract, "build_plan_context", side_effect=plan_context))
        self.stack.enter_context(patch.object(extract, "build_result_context", side_effect=result_context))
        self.stack.enter_context(patch.object(extract, "_open", side_effect=document))

    def run_ledger(self, plans: list[Row], engine: Engine | None = None) -> None:
        extract_ledger_for_company_year(engine or self.engine, self.before, self.after, plans)

    def ledger_payload(self, status: str, **item_overrides: Any) -> Row:
        quote = "完成甲工程验收"
        item: Row = dict(
            id="000001-2024-01", metric="项目", target=quote, actual=quote,
            status=status, target_type="可验事项", counts_in_summary=True, parent_id=None,
            evaluation=None, plan_page=1, plan_quote=quote, result_page=1, result_quote=quote,
        )
        if status == "部分兑现":
            item["result_quote"] = "完成甲工程验收，尚未完成乙工程"
            item["partial_evidence"] = dict(
                page=1, quote="尚未完成乙工程",
                completed="完成甲工程验收", missed="尚未完成乙工程",
            )
        item.update(item_overrides)
        shift = dict(topic="项目", summary="计划摘录", question="验收条件？", before_page=1,
                     before_quote=quote, next_page=1, next_quote=quote)
        return dict(
            schema_version="2.0", execution_year=2024, plan_report_year=2023,
            result_report_year=2024,
            companies=[dict(code="000001", plan_report_id="11", result_report_id="12",
                            score=None, target_shift=shift, items=[item])],
        )


class RoutingAndVerifyTests(PipelineTestBase):
    def test_routed_type_keeps_year_only_direction_and_upgrades_hard_signals(self) -> None:
        for text in (
            "2025年持续提升品牌影响力",
            "2024年扎实推进渠道建设",
            "来年持续优化客户服务体验",
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    routed_type(dict(source_quote=text, target_type="方向表述")),
                    "方向表述",
                )
        for text in (
            "2024年新增100家门店",
            "营收增长１２％",
            "力争实现两位数增长",
            "2025年产能达到五万吨",
            "新增一百家门店",
            "营业收入突破10亿元",
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    routed_type(dict(source_quote=text, target_type="方向表述")),
                    "数值",
                )
        for text in ("2025年建成投产", "完成甲项目验收", "实现营业收入增长"):
            with self.subTest(text=text):
                self.assertEqual(
                    routed_type(dict(source_quote=text, target_type="方向表述")),
                    "可验事项",
                )
        self.assertIsNone(routed_type(dict(source_quote="旧版未分型计划")))
        self.assertEqual(
            routed_type(dict(source_quote="旧版计划", target_type="数值")), "数值"
        )

    def test_pure_directional_year_zero_calls_and_deferred_contract(self) -> None:
        plans = [
            self.plan(1, "持续提升品牌影响力，优化客户服务体验", "方向表述"),
            self.plan(2, "扎实推进渠道建设，深化数字化转型", "方向表述"),
        ]
        self.use_contexts(
            {"11": "。".join(p["source_quote"] for p in plans),
             "12": "持续优化客户服务体验，扎实推进渠道建设。"},
            {"12": "持续优化客户服务体验，扎实推进渠道建设。"},
        )
        # 纯方向年度不会发出任何 HTTP 请求。
        self.run_ledger(plans)
        self.post.assert_not_called()
        self.assertEqual(self.engine.directional_years, 1)
        self.assertEqual((self.engine.passed, self.engine.isolated), (1, 0))
        ledger = load_json(self.engine.ledgers / "2024.json")
        validate_ledger_file(ledger)
        company = ledger["companies"][0]
        self.assertEqual(company["score"], None)
        self.assertEqual(len(company["items"]), 2)
        for index, (item, plan) in enumerate(zip(company["items"], plans), 1):
            self.assertEqual(item["id"], f"000001-2024-{index:02d}")
            self.assertEqual(
                (item["metric"], item["target"], item["plan_page"], item["plan_quote"]),
                (plan["topic"], plan["plan_summary"], plan["source_page"], plan["source_quote"]),
            )
            self.assertEqual(item["status"], "方向性")
            self.assertEqual(item["target_type"], "方向表述")
            self.assertEqual((item["actual"], item["result_summary"]), (DEFERRED_SUMMARY, DEFERRED_SUMMARY))
            self.assertEqual((item["result_page"], item["result_quote"]), (None, ""))
            self.assertEqual((item["counts_in_summary"], item["parent_id"], item["evaluation"]),
                             (True, None, None))
        shift = company["target_shift"]
        self.assertEqual(shift["before_quote"], plans[0]["source_quote"])
        self.assertIn(shift["next_quote"], "持续优化客户服务体验，扎实推进渠道建设。")
        self.assertIn("未作跨年目标比较", shift["summary"])
        # 断点复用：再次运行 0 调用并记录跳过。
        before = (self.engine.cache / "verified" / "ledger-000001-2024")
        self.assertTrue(list(before.glob("*.json")))
        self.run_ledger(plans)
        self.post.assert_not_called()
        self.assertEqual(self.engine.skipped, 1)

    def test_mixed_year_sends_only_hard_targets_and_merges_original_order(self) -> None:
        plans = [
            self.plan(1, "完成甲工程验收", "可验事项"),
            self.plan(2, "持续提升品牌影响力，优化客户服务体验", "方向表述"),
            self.plan(3, "2025年建成投产", "方向表述"),
        ]
        before = "。".join(p["source_quote"] for p in plans)
        after = "完成甲工程验收；建成投产；完善流程"
        self.use_contexts({"11": before, "12": "完善流程，推进项目"}, {"12": after})
        shift = dict(topic="项目", summary="计划摘录", question="验收条件？", before_page=1,
                     before_quote=plans[0]["source_quote"], next_page=1, next_quote="完善流程")

        def item(uid: str, text: str, result: str) -> Row:
            return dict(id=uid, metric="项目", target=text, actual=result, status="达标",
                        target_type="可验事项", counts_in_summary=True, parent_id=None,
                        evaluation=None, result_page=1, result_quote=result)

        response = dict(
            items=[item("000001-2024-01", plans[0]["source_quote"], "完成甲工程验收"),
                   item("000001-2024-03", plans[2]["source_quote"], "建成投产")],
            target_shift=shift,
        )
        self.post.return_value = api_response(response)
        self.run_ledger(plans)
        self.assertEqual(self.post.call_count, 1)
        payload = self.post.call_args.kwargs["json"]
        prompt = payload["messages"][1]["content"]
        self.assertIn(plans[0]["source_quote"], prompt)
        self.assertIn(plans[2]["source_quote"], prompt)
        self.assertNotIn(plans[1]["source_quote"], prompt)
        self.assertNotIn("000001-2024-02", prompt)
        ledger = load_json(self.engine.ledgers / "2024.json")
        validate_ledger_file(ledger)
        items = ledger["companies"][0]["items"]
        self.assertEqual([x["id"] for x in items],
                         ["000001-2024-01", "000001-2024-02", "000001-2024-03"])
        self.assertEqual([x["plan_quote"] for x in items], [p["source_quote"] for p in plans])
        self.assertEqual([x["status"] for x in items], ["达标", "方向性", "达标"])
        deferred = items[1]
        self.assertEqual(
            (deferred["metric"], deferred["target"], deferred["target_type"]),
            (plans[1]["topic"], plans[1]["plan_summary"], "方向表述"),
        )
        self.assertEqual(
            (deferred["actual"], deferred["result_summary"], deferred["result_page"], deferred["result_quote"]),
            (DEFERRED_SUMMARY, DEFERRED_SUMMARY, None, ""),
        )
        self.assertEqual(items[0]["result_quote"], "完成甲工程验收")
        self.assertEqual(items[2]["result_quote"], "建成投产")
        self.assertEqual(self.engine.passed, 1)

    def test_verify_rejects_forged_empty_evidence_and_deferred_fields(self) -> None:
        for status in ("达标", "部分兑现", "未达标"):
            with self.subTest(status=status):
                validate_ledger_file(self.ledger_payload(status))
                for change in (
                    dict(result_page=None, result_quote=""),
                    dict(result_summary=DEFERRED_SUMMARY),
                    dict(result_summary=DEFERRED_SUMMARY, result_page=None, result_quote=""),
                    dict(result_page=None, result_quote=None),
                ):
                    ledger = self.ledger_payload(status, **change)
                    with self.assertRaises((ValidationError, ValueError)):
                        validate_ledger_file(ledger)
        # 方向性条目伪造空字符串但缺少延期标记也会被拒绝。
        bad = self.ledger_payload(
            "方向性", target_type="方向表述", result_page=None, result_quote=""
        )
        with self.assertRaises((ValidationError, ValueError)):
            validate_ledger_file(bad)
        # 非延期但带 result_summary 的字段同样非法。
        bad_summary = self.ledger_payload("待核实", result_page=None, result_quote=None,
                                          result_summary=DEFERRED_SUMMARY)
        with self.assertRaises((ValidationError, ValueError)):
            validate_ledger_file(bad_summary)

    def test_verify_rejects_cross_collection_parent_child(self) -> None:
        root = dict(
            id="000001-2024-01", metric="项目", target="完成甲工程验收", actual="完成甲工程验收",
            status="达标", target_type="可验事项", counts_in_summary=True, parent_id=None,
            evaluation=None, plan_page=1, plan_quote="完成甲工程验收",
            result_page=1, result_quote="完成甲工程验收",
        )
        other = dict(root, id="000002-2024-01")
        child = dict(root, id="000001-2024-02", counts_in_summary=False,
                     parent_id="000002-2024-01")
        shift = dict(topic="项目", summary="计划摘录", question="验收条件？", before_page=1,
                     before_quote="完成甲工程验收", next_page=1, next_quote="完成甲工程验收")
        for parent_id in ("000002-2024-01", "000001-2023-01", None):
            with self.subTest(parent_id=parent_id):
                broken = dict(child, parent_id=parent_id)
                ledger = dict(
                    schema_version="2.0", execution_year=2024,
                    plan_report_year=2023, result_report_year=2024,
                    companies=[
                        dict(code="000001", plan_report_id="11", result_report_id="12",
                             score=None, target_shift=shift, items=[root, broken]),
                        dict(code="000002", plan_report_id="21", result_report_id="22",
                             score=None, target_shift=shift, items=[other]),
                    ],
                )
                with self.assertRaises((ValidationError, ValueError)):
                    validate_ledger_file(ledger)
        # 同一集合内合法父子项仍然通过，避免误伤正式详账。
        child_ok = dict(child, parent_id="000001-2024-01")
        ledger = dict(
            schema_version="2.0", execution_year=2024,
            plan_report_year=2023, result_report_year=2024,
            companies=[dict(code="000001", plan_report_id="11", result_report_id="12",
                            score=None, target_shift=shift, items=[root, child_ok])],
        )
        validate_ledger_file(ledger)

    def test_cli_worker_and_ledger_mode_options(self) -> None:
        args = build_parser().parse_args(["sync", "--workers", "7", "--full-ledger"])
        self.assertEqual((args.workers, args.core_only_ledger), (7, False))
        default = build_parser().parse_args(["sync"])
        self.assertEqual((default.workers, default.core_only_ledger), (5, True))


class ConcurrencyAndBudgetTests(PipelineTestBase):
    def test_scheduler_bounds_workers_and_handles_out_of_order_replies(self) -> None:
        lock = threading.Lock()
        active = [0]
        maximum = [0]
        threads: set[int] = set()
        finished: list[int] = []
        barrier = threading.Barrier(2)
        release_first = threading.Event()

        def send(*args: Any, **kwargs: Any) -> Mock:
            prompt = kwargs["json"]["messages"][1]["content"]
            index = int(prompt.rsplit("-", 1)[1])
            with lock:
                active[0] += 1
                maximum[0] = max(maximum[0], active[0])
                threads.add(threading.get_ident())
            try:
                if index in (0, 1):
                    barrier.wait(timeout=5)
                if index == 0:
                    release_first.wait(timeout=5)
                if index == 1:
                    with lock:
                        finished.append(index)
                    release_first.set()
                else:
                    with lock:
                        finished.append(index)
                return api_response({"marker": prompt})
            finally:
                with lock:
                    active[0] -= 1

        self.post.side_effect = send
        accepted: list[tuple[str, int]] = []
        events: list[Any] = []
        scheduler = self.engine.scheduler = Scheduler(2, self.engine.gate)
        self.engine.after_plans.append(lambda: events.append("after"))

        def apply(result: Row) -> None:
            accepted.append((result["marker"], threading.get_ident()))

        try:
            for index in range(4):
                self.engine.schedule(apply, "plan", "000001", 2020 + index, [str(index)],
                                     f"任务-{index}", lambda response: response)
            scheduler.drain()
            for callback in self.engine.after_plans:
                callback()
        finally:
            scheduler.close()

        self.assertEqual(maximum[0], 2)
        self.assertNotIn(self.main, threads)
        self.assertLessEqual(len(threads), 2)
        # 后发请求先回包，结果仍与各自提示一一对应，应用在主线程执行。
        self.assertEqual(finished[0], 1)
        self.assertLess(finished.index(1), finished.index(0))
        self.assertEqual(sorted(marker for marker, _ in accepted),
                         [f"任务-{i}" for i in range(4)])
        self.assertTrue(all(thread == self.main for _, thread in accepted))
        self.assertEqual(events, ["after"])
        self.assertFalse(scheduler.pending)
        self.assertTrue(scheduler.pool._shutdown)
        self.assertFalse(any(t.is_alive() for t in getattr(scheduler.pool, "_threads", set())))

    def test_same_year_multi_company_concurrent_merge_keeps_order(self) -> None:
        labels = {"000001": "甲", "000002": "乙", "000003": "丙"}
        plan_texts: dict[str, str] = {}
        result_texts: dict[str, str] = {}
        expected: dict[str, Row] = {}
        for index, code in enumerate(labels, 1):
            label = labels[code]
            before = dict(self.before, code=code, announcement_id=f"{index}1", sha256=f"a{index}")
            after = dict(self.after, code=code, announcement_id=f"{index}2", sha256=f"b{index}")
            sources = [f"完成{label}工程验收",
                       "持续提升品牌影响力，优化客户服务体验",
                       f"建成投产{label}项目"]
            plans = [
                self.plan(1, sources[0], "可验事项", report_id=before["announcement_id"]),
                self.plan(2, sources[1], "方向表述", report_id=before["announcement_id"]),
                self.plan(3, sources[2], "方向表述", report_id=before["announcement_id"]),
            ]
            plan_texts[before["announcement_id"]] = "。".join(sources)
            plan_texts[after["announcement_id"]] = f"完善流程{label}，推进项目"
            result_texts[after["announcement_id"]] = (
                f"完成{label}工程验收；建成投产{label}；完善流程{label}"
            )
            shift = dict(topic="项目", summary="计划摘录", question="验收条件？", before_page=1,
                         before_quote=sources[0], next_page=1, next_quote=f"完善流程{label}")
            response = dict(
                items=[
                    dict(id=f"{code}-2024-01", metric=f"项目{label}", target=sources[0],
                         actual=f"完成{label}工程验收", status="达标", target_type="可验事项",
                         counts_in_summary=True, parent_id=None, evaluation=None,
                         result_page=1, result_quote=f"完成{label}工程验收"),
                    dict(id=f"{code}-2024-03", metric=f"项目{label}", target=sources[2],
                         actual=f"建成投产{label}", status="达标", target_type="可验事项",
                         counts_in_summary=True, parent_id=None, evaluation=None,
                         result_page=1, result_quote=f"建成投产{label}"),
                ],
                target_shift=shift,
            )
            expected[code] = dict(before=before, after=after, plans=plans, response=response)
        self.use_contexts(plan_texts, result_texts)

        lock = threading.Lock()
        active = [0]
        maximum = [0]
        finished: list[str] = []
        barrier = threading.Barrier(3)
        release = threading.Event()

        def send(*args: Any, **kwargs: Any) -> Mock:
            prompt = kwargs["json"]["messages"][1]["content"]
            match = re.search(r"(\d{6}) 执行年 2024", prompt)
            self.assertIsNotNone(match)
            code = match.group(1)
            with lock:
                active[0] += 1
                maximum[0] = max(maximum[0], active[0])
            try:
                barrier.wait(timeout=5)
                if code != "000003":
                    release.wait(timeout=5)
                with lock:
                    finished.append(code)
                if code == "000003":
                    release.set()
                return api_response(expected[code]["response"])
            finally:
                with lock:
                    active[0] -= 1

        self.post.side_effect = send
        scheduler = self.engine.scheduler = Scheduler(3, self.engine.gate)
        observed: list[int] = []
        self.engine.after_plans.append(
            lambda: observed.append(len(load_json(self.engine.ledgers / "2024.json")["companies"]))
        )
        try:
            for code, row in expected.items():
                extract_ledger_for_company_year(
                    self.engine, row["before"], row["after"], row["plans"]
                )
            scheduler.drain()
            for callback in self.engine.after_plans:
                callback()
        finally:
            scheduler.close()

        self.assertEqual(maximum[0], 3)
        self.assertEqual(finished[0], "000003")
        self.assertEqual(observed, [3])
        ledger = load_json(self.engine.ledgers / "2024.json")
        validate_ledger_file(ledger)
        self.assertEqual([c["code"] for c in ledger["companies"]],
                         ["000001", "000002", "000003"])
        for company in ledger["companies"]:
            code = company["code"]
            items = company["items"]
            self.assertEqual([x["id"] for x in items],
                             [f"{code}-2024-01", f"{code}-2024-02", f"{code}-2024-03"])
            self.assertEqual([x["status"] for x in items], ["达标", "方向性", "达标"])
            label = labels[code]
            self.assertEqual(items[0]["plan_quote"], f"完成{label}工程验收")
            self.assertEqual(items[1]["plan_quote"], "持续提升品牌影响力，优化客户服务体验")
            self.assertEqual(items[2]["plan_quote"], f"建成投产{label}项目")
            self.assertEqual(items[1]["result_summary"], DEFERRED_SUMMARY)
            self.assertEqual((items[1]["result_page"], items[1]["result_quote"]), (None, ""))
            self.assertEqual(items[0]["result_quote"], f"完成{label}工程验收")
            self.assertEqual(items[2]["result_quote"], f"建成投产{label}")
        self.assertEqual(self.engine.passed, 3)
        self.assertEqual(self.engine.isolated, 0)

    def test_rate_gate_rpm_tpm_backoff_and_oversized_request(self) -> None:
        now = [0.0]

        def sleep(delay: float) -> None:
            now[0] += delay

        def clock() -> float:
            return now[0]
        rpm_gate = RateGate(2, 1000, clock, sleep, lambda: 0.0)
        rpm_gate.acquire(10)
        rpm_gate.acquire(10)
        self.assertAlmostEqual(now[0], 0.0)
        rpm_gate.acquire(10)
        self.assertAlmostEqual(now[0], 30.0)
        rpm_gate.acquire(10)
        self.assertAlmostEqual(now[0], 60.0)

        now[0] = 0.0
        tpm_gate = RateGate(60, 100, clock, sleep, lambda: 0.0)
        tpm_gate.acquire(60)
        self.assertAlmostEqual(now[0], 0.0)
        tpm_gate.acquire(60)
        self.assertAlmostEqual(now[0], 12.0)
        before = now[0]
        with self.assertRaisesRegex(ValueError, "TPM"):
            tpm_gate.acquire(101)
        self.assertAlmostEqual(now[0], before)
        # 全局退避对所有后续请求生效。
        tpm_gate.backoff(0, 45)
        tpm_gate.acquire(10)
        self.assertAlmostEqual(now[0], 57.0)

    def test_retry_after_seconds_http_date_and_malformed(self) -> None:
        for header, expected in (
            ("6", 6.0),
            (formatdate(1_800_000_010, usegmt=True), 10.0),
            ("not-a-date", 0.0),
            ("Wed, 32 Nov 2026 99:99:99 GMT", 0.0),
            ("", 0.0),
        ):
            with self.subTest(header=header), patch.object(
                transport.time, "time", return_value=1_800_000_000.0
            ):
                self.post.return_value = Mock(status_code=429, headers={"Retry-After": header})
                reply = transport.post(
                    transport.Request("https://api.deepseek.com/chat/completions",
                                      "sk-密钥", {"model": "deepseek-flash"}, 10)
                )
                self.assertEqual((reply.error, reply.fatal), ("HTTP_429", False))
                self.assertAlmostEqual(reply.retry_after, expected)

        cases = [
            ("6", 6.25),
            (formatdate(1_800_000_010, usegmt=True), 10.25),
            ("malformed", 1.25),
        ]
        for index, (header, expected) in enumerate(cases):
            with self.subTest(header=header):
                now = [0.0]
                self.post.reset_mock()
                self.post.side_effect = [
                    Mock(status_code=429, headers={"Retry-After": header}),
                    api_response({"ok": True}),
                ]
                engine = self.new_engine(
                    clock=lambda: now[0],
                    sleep=lambda delay: now.__setitem__(0, now[0] + delay),
                    jitter=lambda: 0.25,
                )
                with patch.object(transport.time, "time", return_value=1_800_000_000.0):
                    engine.batch("plan", "000001", 2020 + index, ["11"], "模拟提示",
                                 lambda response: response)
                self.assertAlmostEqual(now[0], expected)
                self.assertEqual(self.post.call_count, 2)
                events = [
                    json.loads(line) for line in
                    (self.root / "telemetry" / f"{engine.run_id}.jsonl").read_text().splitlines()
                ]
                self.assertEqual([event["error_code"] for event in events], ["HTTP_429", ""])
        # 4xx 不可重试错误立即失败，不做无意义退避。
        self.post.reset_mock()
        self.post.side_effect = [Mock(status_code=400, headers={})]
        engine = self.new_engine(clock=lambda: 0.0, sleep=lambda delay: None, jitter=lambda: 0.0)
        self.assertIsNone(
            engine.batch("plan", "000001", 2030, ["11"], "模拟提示", lambda response: response)
        )
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(engine.isolated, 1)

    def test_concurrent_budget_boundary_pause_and_cleanup(self) -> None:
        prompt = "预算并发提示词"
        amount = self.engine._reservation_micro(prompt)
        budget = Decimal(2 * amount).scaleb(-6)
        engine = self.new_engine(max_cost_rmb=budget)
        self.post.side_effect = lambda *args, **kwargs: api_response({"ok": True})
        accepted: list[Row] = []
        scheduler = engine.scheduler = Scheduler(2, engine.gate)
        error: BudgetExceeded | None = None
        try:
            try:
                for index in range(4):
                    engine.schedule(lambda result: accepted.append(result), "plan", "000001",
                                    2020 + index, [str(index)], prompt,
                                    lambda response: response)
                scheduler.drain()
            except BudgetExceeded as exc:
                error = exc
        finally:
            scheduler.close()

        self.assertIsNotNone(error)
        self.assertIn("预算暂停", str(error))
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(engine.reserved_micro, 2 * amount)
        pause = load_json(self.root / "budget_pause.json")
        self.assertEqual((pause["code"], pause["year"], pause["stage"]),
                         ("000001", 2022, "plan"))
        self.assertEqual(pause["reserved_micro"], 2 * amount)
        self.assertIn("预算暂停", pause["reason"])
        self.assertEqual(len(pause["input_sha"]), 64)
        self.assertEqual([item["ok"] for item in accepted], [True, True])
        self.assertFalse(scheduler.pending)
        self.assertTrue(scheduler.pool._shutdown)
        self.assertFalse(any(t.is_alive() for t in getattr(scheduler.pool, "_threads", set())))
        with self.assertRaises(RuntimeError):
            scheduler.pool.submit(lambda: None)
        reservations = list((self.root / "reservations" / engine.run_id).glob("*.json"))
        self.assertEqual(len(reservations), 2)

    def test_budget_reservation_lock_exact_boundary(self) -> None:
        prompt = "并发预留"
        amount = self.engine._reservation_micro(prompt)
        engine = self.new_engine(max_cost_rmb=Decimal(2 * amount).scaleb(-6))

        def reserve(_: int) -> bool:
            try:
                engine.reserve(prompt)
                return True
            except BudgetExceeded:
                return False

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(reserve, range(8)))
        self.assertEqual(sum(results), 2)
        self.assertEqual(engine.reserved_micro, 2 * amount)
        self.assertLessEqual(Decimal(engine.reserved_micro).scaleb(-6), engine.max_cost_rmb)


class RepairAndIsolationTests(PipelineTestBase):
    def _hard_setup(self) -> list[Row]:
        plans = [
            self.plan(1, "完成甲工程验收", "可验事项"),
            self.plan(2, "完成乙工程验收", "可验事项"),
            self.plan(3, "完成丙工程验收", "可验事项"),
        ]
        before = "。".join(p["source_quote"] for p in plans)
        after = "完成甲工程验收；完成乙工程验收；完成丙工程验收；完善流程"
        self.use_contexts({"11": before, "12": "完善流程，推进项目"}, {"12": after})
        return plans

    def _response_item(self, uid: str, quote: str, **extra: Any) -> Row:
        item = dict(
            id=uid, metric="项目", target=quote, actual=quote, status="达标",
            target_type="可验事项", counts_in_summary=True, parent_id=None,
            evaluation=None, result_page=1, result_quote=quote,
        )
        item.update(extra)
        return item

    def _shift(self) -> Row:
        return dict(topic="项目", summary="计划摘录", question="验收条件？", before_page=1,
                    before_quote="完成甲工程验收", next_page=1, next_quote="完善流程")

    def test_repeated_unsolvable_signature_stops_after_second_attempt(self) -> None:
        def validate(response: Row) -> Row:
            if response.get("good"):
                return response
            raise ValueError("引用未命中：模拟不可解错误")

        self.post.side_effect = [
            api_response({"bad": 1}),
            api_response({"bad": 1}),
            api_response({"good": True}),
        ]
        result = self.engine.batch("plan", "000001", 2030, ["11"], "模拟提示", validate)
        self.assertIsNone(result)
        self.assertEqual(self.post.call_count, 2)
        queue = load_json(self.root / "review_queue" / "plan-000001-2030.json")
        self.assertEqual(len(queue["attempts"]), 2)
        self.assertEqual([x["error_code"] for x in queue["attempts"]], ["QUOTE", "QUOTE"])
        self.assertEqual(self.engine.isolated, 1)

    def test_empty_reason_keeps_three_rounds(self) -> None:
        def validate(response: Row) -> Row:
            reason = extract._empty_reason(response, "plans")
            if reason or response.get("plans"):
                return response
            raise ValueError("响应缺少计划")

        self.post.side_effect = [api_response({"plans": []}) for _ in range(3)]
        self.assertIsNone(
            self.engine.batch("plan", "000001", 2031, ["11"], "模拟提示", validate)
        )
        self.assertEqual(self.post.call_count, 3)
        queue = load_json(self.root / "review_queue" / "plan-000001-2031.json")
        self.assertEqual(len(queue["attempts"]), 3)
        self.assertEqual({x["error_code"] for x in queue["attempts"]}, {"EMPTY_REASON"})
        self.assertEqual(self.engine.isolated, 1)

    def test_empty_reason_can_recover_on_third_round(self) -> None:
        def validate(response: Row) -> Row:
            reason = extract._empty_reason(response, "plans")
            if reason or response.get("plans"):
                return response
            raise ValueError("响应缺少计划")

        valid = {"plans": [{"topic": "项目", "plan_summary": "计划",
                            "source_page": 1, "source_quote": "正文"}]}
        self.post.side_effect = [
            api_response({"plans": []}),
            api_response({"plans": []}),
            api_response(valid),
        ]
        result = self.engine.batch("plan", "000001", 2032, ["11"], "模拟提示", validate)
        self.assertEqual(result, valid)
        self.assertEqual(self.post.call_count, 3)
        self.assertEqual((self.engine.repaired, self.engine.isolated), (1, 0))
        self.assertFalse((self.root / "review_queue" / "plan-000001-2032.json").exists())

    def test_targeted_repair_merges_subset_and_revalidates_whole_batch(self) -> None:
        plans = self._hard_setup()
        first_items = [
            self._response_item("000001-2024-01", "完成甲工程验收"),
            self._response_item("000001-2024-02", "错误引文"),
            self._response_item("000001-2024-03", "完成丙工程验收"),
        ]
        fixed = self._response_item("000001-2024-02", "完成乙工程验收")
        self.post.side_effect = [
            api_response(dict(items=first_items, target_shift=self._shift())),
            api_response({"items": [fixed]}),
        ]
        self.run_ledger(plans)
        self.assertEqual(self.post.call_count, 2)
        second = self.post.call_args_list[1].kwargs["json"]["messages"][1]["content"]
        self.assertIn("000001-2024-02", second)
        self.assertIn("完成乙工程验收", second)
        self.assertNotIn("000001-2024-01", second)
        self.assertNotIn("000001-2024-03", second)
        ledger = load_json(self.engine.ledgers / "2024.json")
        validate_ledger_file(ledger)
        items = ledger["companies"][0]["items"]
        self.assertEqual([x["id"] for x in items],
                         ["000001-2024-01", "000001-2024-02", "000001-2024-03"])
        self.assertEqual([x["result_quote"] for x in items],
                         ["完成甲工程验收", "完成乙工程验收", "完成丙工程验收"])
        self.assertEqual(items[1]["status"], "达标")
        self.assertEqual((self.engine.repaired, self.engine.isolated), (1, 0))

    def test_targeted_repair_rejects_unauthorized_pack(self) -> None:
        for index, pack in enumerate((
            dict(items=[self._response_item("000001-2024-02", "完成乙工程验收")],
                 target_shift=self._shift()),
            dict(items=[self._response_item("000001-2024-02", "完成乙工程验收"),
                        dict(self._response_item("000001-2024-01", "完成甲工程验收"),
                             actual="被篡改")]),
        )):
            with self.subTest(index=index):
                root = self.root / f"reject-{index}"
                root.mkdir()
                engine = self.new_engine(cache=root, plans=root / "plans",
                                         ledgers=root / "ledgers")
                plans = self._hard_setup()
                first_items = [
                    self._response_item("000001-2024-01", "完成甲工程验收"),
                    self._response_item("000001-2024-02", "错误引文"),
                    self._response_item("000001-2024-03", "完成丙工程验收"),
                ]
                self.post.reset_mock()
                self.post.side_effect = [
                    api_response(dict(items=first_items, target_shift=self._shift())),
                    api_response(pack),
                    api_response(pack),
                ]
                self.run_ledger(plans, engine)
                self.assertFalse((root / "ledgers" / "2024.json").exists())
                self.assertEqual(engine.isolated, 1)
                self.assertGreaterEqual(self.post.call_count, 2)
                queue = load_json(root / "review_queue" / "ledger-000001-2024.json")
                self.assertIn("只可按顺序修正指定条目",
                              queue["attempts"][-1]["error"])
                self.assertEqual(queue["attempts"][-1]["error_code"], "ORDER")

    def test_repair_refuses_cross_collection_parent_child(self) -> None:
        base_plans = self._hard_setup()
        cases = (("child-failed", 1), ("parent-failed", 0))
        for index, (label, failed_index) in enumerate(cases):
            with self.subTest(label=label):
                root = self.root / f"parent-{index}"
                root.mkdir()
                engine = self.new_engine(cache=root, plans=root / "plans",
                                         ledgers=root / "ledgers")
                plans = base_plans
                parent_id = "000001-2024-01"
                quotes = ["完成甲工程验收", "完成乙工程验收", "完成丙工程验收"]
                items = []
                for i, quote in enumerate(quotes, 1):
                    extra: dict[str, Any] = {}
                    if i == 2:
                        extra = dict(counts_in_summary=False, parent_id=parent_id)
                    items.append(self._response_item(f"000001-2024-0{i}", quote, **extra))
                items[failed_index]["result_quote"] = "错误引文"
                fixed_items = []
                for i, quote in enumerate(quotes, 1):
                    extra = dict(counts_in_summary=False, parent_id=parent_id) if i == 2 else {}
                    fixed_items.append(self._response_item(f"000001-2024-0{i}", quote, **extra))
                self.post.reset_mock()
                self.post.side_effect = [
                    api_response(dict(items=items, target_shift=self._shift())),
                    api_response(dict(items=fixed_items, target_shift=self._shift())),
                ]
                self.run_ledger(plans, engine)
                self.assertEqual(self.post.call_count, 2)
                second = self.post.call_args_list[1].kwargs["json"]
                self.assertEqual(len(second["messages"]), 4)
                self.assertIn("核验失败", second["messages"][-1]["content"])
                self.assertNotIn("仅返回指定条目", second["messages"][-1]["content"])
                ledger = load_json(root / "ledgers" / "2024.json")
                validate_ledger_file(ledger)
                self.assertEqual([x["id"] for x in ledger["companies"][0]["items"]],
                                 ["000001-2024-01", "000001-2024-02", "000001-2024-03"])
                self.assertEqual((engine.repaired, engine.isolated), (1, 0))


class TelemetryAndReviewTests(PipelineTestBase):
    def test_telemetry_fields_missing_usage_and_sanitization(self) -> None:
        prompt = "长提示词正文标记" * 100
        engine = self.new_engine(max_cost_rmb="5")
        self.post.return_value = api_response({"ok": True})
        result = engine.batch("plan", "000001", 2020, ["11"], prompt,
                              lambda response: response)
        self.assertEqual(result, {"ok": True})
        amount = engine._reservation_micro(prompt)
        self.assertEqual(engine.reserved_micro, amount)
        path = self.root / "telemetry" / f"{engine.run_id}.jsonl"
        raw = path.read_text(encoding="utf-8")
        events = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["task_key"], "plan-000001-2020")
        self.assertEqual(event["stage"], "plan")
        self.assertEqual(event["attempt"], 1)
        self.assertIsInstance(event["elapsed_ms"], int)
        self.assertGreaterEqual(event["elapsed_ms"], 0)
        self.assertEqual(event["input_sha"], extract._digest(
            ["v4", extract.SYSTEM, engine.model, ["11"], (), prompt, None]
        ))
        self.assertEqual(event["finish_reason"], "stop")
        self.assertEqual(event["error_code"], "")
        self.assertEqual(event["reserved_micro"], amount)
        self.assertEqual(event["estimated_micro"], 2 * 10 + 8 * 5)
        self.assertEqual(
            [event[key] for key in ("prompt_tokens", "completion_tokens",
                                    "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")],
            [10, 5, 6, 4],
        )
        self.assertEqual((engine.cache_hits, engine.cache_misses), (6, 4))
        self.assertNotIn(self.settings["DEEPSEEK_API_KEY"], raw)
        self.assertNotIn("长提示词正文标记", raw)

        # 缺少 usage 的回包记录 estimated_micro=null，不虚估费用。
        engine2 = self.new_engine()
        reply = Reply(content=json.dumps({"ok": True}), finish="stop",
                      usage={}, elapsed_ms=17)
        with patch.object(extract, "post", return_value=reply):
            self.assertEqual(
                engine2.batch("plan", "000001", 2021, ["12"], "缺用量提示",
                              lambda response: response),
                {"ok": True},
            )
        event2 = json.loads(
            (self.root / "telemetry" / f"{engine2.run_id}.jsonl").read_text().splitlines()[0]
        )
        self.assertIsNone(event2["estimated_micro"])
        self.assertIsNone(event2["prompt_tokens"])
        self.assertEqual(event2["elapsed_ms"], 17)
        self.assertEqual(event2["finish_reason"], "stop")
        self.assertEqual(engine2.unknown_usage, 1)
        self.assertEqual(engine2.inputs, 0)

        # 响应正文中的密钥会被替换，不会进入断点或遥测。
        self.post.reset_mock()
        self.post.return_value = api_response({"echo": self.settings["DEEPSEEK_API_KEY"]})
        reply_secret = transport.post(transport.Request(
            "https://api.deepseek.com/chat/completions",
            self.settings["DEEPSEEK_API_KEY"], {"model": "deepseek-flash"}, 10,
        ))
        self.assertNotIn(self.settings["DEEPSEEK_API_KEY"], reply_secret.content)
        self.assertIn("[已隐藏]", reply_secret.content)

    def test_summary_review_pack_groups_codes_excerpts_and_degrades(self) -> None:
        pdf_dir = self.root / "pdfs"
        pdf = write_pdf(
            pdf_dir / "900002.pdf",
            ["本年度实现营业收入一百亿元，同比增长百分之十，主营业务稳步增长。"],
        )
        write_pdf(
            pdf_dir / "900001.pdf",
            ["公司经营计划：持续提升品牌影响力，优化客户服务体验。"],
        )
        mapping = {"900001": pdf_dir / "900001.pdf", "900002": pdf,
                   "900003": pdf_dir / "missing.pdf"}
        queues: dict[str, Row] = {
            "ledger-000001-2024": dict(
                ids=["900001", "900002"],
                attempts=[dict(
                    error="000001-2024-01 实绩实绩未命中，模型摘录有误",
                    raw=json.dumps({"items": [{
                        "id": "000001-2024-01", "metric": "营业收入",
                        "target": "一百亿元", "actual": "一百亿元",
                        "result_page": 1, "result_quote": "营业收入一百亿元",
                    }]}, ensure_ascii=False),
                    error_code="QUOTE", item_ids=["000001-2024-01"], signature="x",
                )],
            ),
            "ledger-000002-2024": dict(
                ids=["900002"],
                attempts=[dict(
                    error="口径不同须人工核对 000002-2023-01",
                    raw=json.dumps({"items": [{
                        "id": "000002-2023-01", "metric": "营业收入",
                        "plan_page": 1, "plan_quote": "营业收入一百亿元",
                    }]}, ensure_ascii=False),
                    error_code="MANUAL", item_ids=["000002-2023-01"], signature="x",
                )],
            ),
            "ledger-000003-2024": dict(
                ids=["900001"],
                attempts=[dict(
                    error="000003-2024-01 物理页越界",
                    raw=json.dumps({"items": [{
                        "id": "000003-2024-01", "metric": "指标",
                        "result_page": 999, "result_quote": "超出页数",
                    }]}, ensure_ascii=False),
                    error_code="PAGE", item_ids=["000003-2024-01"], signature="x",
                )],
            ),
            "ledger-000004-2024": dict(
                ids=["900001"],
                attempts=[dict(
                    error="000004-2024-01 缺少页码字段",
                    raw=json.dumps({"items": [{
                        "id": "000004-2024-01", "metric": "指标",
                    }]}, ensure_ascii=False),
                    error_code="SCHEMA", item_ids=["000004-2024-01"], signature="x",
                )],
            ),
            "ledger-000006-2024": dict(
                ids=["invalid"],
                attempts=[dict(
                    error="000006-2024-01 物理页无法定位",
                    raw=json.dumps({"items": [{
                        "id": "000006-2024-01", "metric": "指标",
                        "result_page": 1, "result_quote": "无来源",
                    }]}, ensure_ascii=False),
                    error_code="PAGE", item_ids=["000006-2024-01"], signature="x",
                )],
            ),
            "plan-000005-2024": dict(
                ids=["900001"],
                attempts=[dict(error="网络或响应异常", raw="", error_code="TRANSPORT",
                               item_ids=[], signature="x")],
            ),
            "plan-000007-2024": dict(
                ids=["900003"],
                attempts=[dict(error="原件无法读取", raw="", error_code="SOURCE",
                               item_ids=[], signature="x")],
            ),
            "plan-000008-2024": dict(
                ids=["900001"],
                attempts=[dict(
                    error="计划第1条 source_quote 未命中",
                    raw=json.dumps({"plans": [{
                        "topic": "长文本", "plan_summary": "长" * 1000,
                        "source_page": 1, "source_quote": "不存在的引文",
                    }]}, ensure_ascii=False),
                    error_code="SCHEMA", item_ids=["计划第1条"], signature="x",
                )],
            ),
        }
        for key, data in queues.items():
            save_json(self.root / "review_queue" / f"{key}.json", data)
        engine = self.new_engine()
        engine.reviews.update(queues)
        output = io.StringIO()
        with patch.object(review, "pdf_path_for", side_effect=lambda rid: mapping[rid]), \
                redirect_stdout(output):
            engine.summary()
        pack = (self.root / "review_pack.md").read_text(encoding="utf-8")
        self.assertIn("抽取统计", output.getvalue())
        positions = [pack.index(f"## {code}") for code in
                     ("MANUAL", "PAGE", "QUOTE", "SCHEMA", "SOURCE", "TRANSPORT")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("900002 物理第 1 页", pack)
        self.assertIn("营业收入一百亿元", pack)
        self.assertIn("物理第 999 页越界", pack)
        self.assertIn("缺少可定位物理页", pack)
        self.assertIn("未提供可定位原句", pack)
        self.assertIn("无回包", pack)
        self.assertIn("人工核对期间、单位和正反证据", pack)
        self.assertIn("核对额度与接口后续跑断点", pack)
        self.assertNotIn("长" * 220, pack)


class HealthReplayAndPublishTests(PipelineTestBase):
    def test_health_warns_short_slice_and_no_text_layer(self) -> None:
        pdf_dir = self.root / "health-pdf"
        write_pdf(pdf_dir / "1001.pdf",
                  ["合并利润表", "单位：元", "营业总收入 100 90"])
        write_pdf(pdf_dir / "1002.pdf", ["会被 text_issue 拦截的原件"])
        write_pdf(pdf_dir / "1003.pdf", [""])
        rows = [
            dict(code="000001", year=2024, announcement_id="1001", sha256="s1"),
            dict(code="000001", year=2023, announcement_id="1002", sha256="s2",
                 text_issue=TEXT_ISSUE),
            dict(code="000001", year=2022, announcement_id="1003", sha256="s3"),
            dict(code="999999", year=2024, announcement_id="1004", sha256="s4"),
        ]
        save_json(self.root / "coverage.json", [
            dict(code="000001", year=2020, status="未披露", reason="公告未发现"),
            dict(code="000001", year=2024, status="已对账", reason="已有年度账本"),
        ])
        self.engine.directional_years = 2
        self.engine.hard_batches = 3
        self.engine.unknown_batches = 1
        company = CompanyConfig("000001", "测试公司", "org1", "szse", "A股")
        failures = {("000001", 2021): "采集失败模拟"}
        output = io.StringIO()
        with patch.object(sync, "CACHE_DIR", self.root), \
                patch.object(sync, "pdf_path_for", side_effect=lambda rid: pdf_dir / f"{rid}.pdf"), \
                patch.object(sync, "build_plan_context", side_effect=lambda row: (
                    "=== PDF物理第 1 页 ===\n短计划" if row["announcement_id"] == "1001" else
                    "=== PDF物理第 1 页 ===\n持续推进主营业务发展，提升核心竞争力，优化客户服务体验，"
                    "加强成本管控，拓展重点区域市场，完善供应链管理，实现稳健经营和高质量发展。"
                )), redirect_stdout(output):
            _health(rows, (company,), self.engine, failures)
        text = output.getvalue()
        self.assertIn("免费门禁体检", text)
        self.assertIn("采集失败 1", text)
        self.assertIn("纯方向零调用 2 年", text)
        self.assertIn("需调用硬目标 3 批", text)
        self.assertIn("计划待分型按全量估费 1 批", text)
        self.assertIn("未披露（疑似漏采） 1", text)
        self.assertIn("000001-2020", text)
        self.assertIn("计划切片偏短（不足60字） 1", text)
        self.assertIn("000001-2024/1001", text)
        self.assertIn("无文字层或未识别合并利润表（请排查扫描件） 2", text)
        self.assertIn("000001-2022/1003", text)
        self.assertIn("000001-2023/1002", text)
        self.assertNotIn("999999", text)
        self.assertNotIn("1004", text)

    def test_v3_and_v4_plan_checkpoint_replay(self) -> None:
        company = CompanyConfig("000001", "测试公司", "org1", "szse", "A股")
        context = "=== PDF物理第 1 页 ===\n完成甲工程验收"
        self.use_contexts({"11": "完成甲工程验收"}, {})
        engine = self.engine
        plan = dict(topic="项目", plan_summary="完成甲工程验收", source_page=1,
                    source_quote="完成甲工程验收")
        title = "测试公司 2023 年报，执行年 2024。"
        legacy = f"{title}\n{extract.PLAN}\n{context}"
        v3_digest = extract._digest(
            ["v3", extract.SYSTEM, engine.model, ["11"], ("a",), legacy]
        )
        save_json(self.root / "verified" / "plan-000001-2023" / f"{v3_digest}.json", dict(
            ids=["11"], digest=v3_digest, response={"plans": [plan]}
        ))
        saved = extract_plans_for_company(engine, company, [self.before])
        self.post.assert_not_called()
        self.assertEqual(engine.skipped, 1)
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["report_id"], "11")
        self.assertNotIn("target_type", saved[0])
        validate_plan_file(load_json(self.engine.plans / "000001.json"))

        # v4 新断点：按新提示词与输入指纹落盘，并可跨引擎复用。
        self.post.reset_mock()
        self.post.side_effect = [api_response({"plans": [
            dict(topic="项目", plan_summary="完成甲工程验收", source_page=1,
                 source_quote="完成甲工程验收", target_type="可验事项"),
        ]})]
        engine_v4 = self.new_engine(cache=self.root / "v4-plan",
                                    plans=self.root / "v4-plan" / "plans",
                                    ledgers=self.root / "v4-plan" / "ledgers")
        extract_plans_for_company(engine_v4, company, [self.before])
        self.assertEqual(self.post.call_count, 1)
        prompt_v4 = self.post.call_args.kwargs["json"]["messages"][1]["content"]
        title_v4 = "测试公司 2023 年报，执行年 2024。"
        v4_digest = extract._digest([
            "v4", extract.SYSTEM, engine_v4.model, ["11"], ("a",),
            f"{extract.PLAN_RULES}\n{title_v4}\n{context}", None,
        ])
        checkpoint = (self.root / "v4-plan" / "verified" / "plan-000001-2023" /
                      f"{v4_digest}.json")
        self.assertTrue(checkpoint.exists())
        self.assertIn(context.splitlines()[-1], prompt_v4)
        engine_replay = self.new_engine(cache=self.root / "v4-plan",
                                        plans=self.root / "v4-plan" / "plans",
                                        ledgers=self.root / "v4-plan" / "ledgers")
        extract_plans_for_company(engine_replay, company, [self.before])
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(engine_replay.skipped, 1)

    def test_old_checkpoint_still_revalidated(self) -> None:
        prompt = "旧断点复核提示"
        legacy = "旧版提示词"
        v3_digest = extract._digest(
            ["v3", extract.SYSTEM, self.engine.model, ["11"], (), legacy]
        )
        save_json(self.root / "verified" / "plan-000001-2023" / f"{v3_digest}.json", dict(
            ids=["11"], digest=v3_digest, response={"bad": True}
        ))

        def validate(response: Row) -> Row:
            if response.get("good"):
                return response
            raise ValueError("旧断点内容失效")

        self.post.return_value = api_response({"good": True})
        result = self.engine.batch("plan", "000001", 2023, ["11"], prompt, validate,
                                   legacy=legacy)
        self.assertEqual(result, {"good": True})
        self.assertEqual(self.post.call_count, 1)
        v4_digest = extract._digest(
            ["v4", extract.SYSTEM, self.engine.model, ["11"], (), prompt, None]
        )
        self.assertTrue(
            (self.root / "verified" / "plan-000001-2023" / f"{v4_digest}.json").exists()
        )

    def test_v3_and_v4_ledger_checkpoint_replay(self) -> None:
        plans = [
            self.plan(1, "完成甲工程验收"),
            self.plan(2, "完成乙工程验收"),
        ]
        before = "。".join(p["source_quote"] for p in plans)
        after = "完成甲工程验收；完成乙工程验收；完善流程"
        upcoming = "完善流程，推进项目"
        self.use_contexts({"11": before, "12": upcoming}, {"12": after})
        shift = dict(topic="项目", summary="计划摘录", question="验收条件？", before_page=1,
                     before_quote=plans[0]["source_quote"], next_page=1, next_quote="完善流程")
        items = [
            dict(id="000001-2024-01", metric="项目", target="完成甲工程验收",
                 actual="完成甲工程验收", status="达标", target_type="可验事项",
                 counts_in_summary=True, parent_id=None, evaluation=None,
                 result_page=1, result_quote="完成甲工程验收"),
            dict(id="000001-2024-02", metric="项目", target="完成乙工程验收",
                 actual="完成乙工程验收", status="达标", target_type="可验事项",
                 counts_in_summary=True, parent_id=None, evaluation=None,
                 result_page=1, result_quote="完成乙工程验收"),
        ]
        prior = [dict(p, id=f"000001-2024-{i:02d}") for i, p in enumerate(plans, 1)]
        original = "=== PDF物理第 1 页 ===\n" + before
        actual = "=== PDF物理第 1 页 ===\n" + after
        upcoming_context = "=== PDF物理第 1 页 ===\n" + upcoming
        body = (f"原计划：\n{original}\n已核验计划：{json.dumps(prior, ensure_ascii=False)}"
                f"\n实绩：\n{actual}\n次年计划：\n{upcoming_context}")
        legacy = f"000001 执行年 2024。\n{extract.LEDGER}\n{body}"
        engine = self.engine
        v3_digest = extract._digest([
            "v3", extract.SYSTEM, engine.model, ["11", "12"], ("a", "b"), legacy,
        ])
        save_json(self.root / "verified" / "ledger-000001-2024" / f"{v3_digest}.json", dict(
            ids=["11", "12"], digest=v3_digest,
            response={"items": items, "target_shift": shift},
        ))
        self.run_ledger(plans)
        self.post.assert_not_called()
        self.assertEqual(engine.skipped, 1)
        saved = load_json(self.root / "ledgers" / "2024.json")
        validate_ledger_file(saved)
        self.assertEqual([x["result_quote"] for x in saved["companies"][0]["items"]],
                         ["完成甲工程验收", "完成乙工程验收"])

        # v4 新断点：混合年度仅送硬目标，新指纹含 routing；第二次运行直接复用。
        root2 = self.root / "v4-ledger"
        root2.mkdir()
        engine2 = self.new_engine(cache=root2, plans=root2 / "plans",
                                  ledgers=root2 / "ledgers")
        mixed_plans = [
            self.plan(1, "完成甲工程验收", "可验事项"),
            self.plan(2, "持续提升品牌影响力，优化客户服务体验", "方向表述"),
            self.plan(3, "完成乙工程验收", "可验事项"),
        ]
        mixed_before = "。".join(p["source_quote"] for p in mixed_plans)
        self.post.reset_mock()
        self.post.side_effect = [api_response({
            "items": [
                items[0],
                dict(items[1], id="000001-2024-03"),
            ],
            "target_shift": shift,
        })]
        # 上下文补丁按同一字典键工作，此处整体重设 11/12 的文本。
        with patch.object(extract, "build_plan_context", side_effect=lambda report: (
                "=== PDF物理第 1 页 ===\n" +
                (mixed_before if report["announcement_id"] == "11" else upcoming))), \
                patch.object(extract, "build_result_context",
                             return_value="=== PDF物理第 1 页 ===\n" + after), \
                patch.object(extract, "_open", side_effect=lambda report: nullcontext([
                    Mock(**{"get_text.return_value": (
                        mixed_before if report["announcement_id"] == "11"
                        else after + "\n" + upcoming
                    )})
                ])):
            self.run_ledger(mixed_plans, engine2)
            self.assertEqual(self.post.call_count, 1)
            prompt = self.post.call_args.kwargs["json"]["messages"][1]["content"]
            mixed_prior = [dict(p, id=f"000001-2024-{i:02d}")
                           for i, p in enumerate(mixed_plans, 1)]
            v4_digest = extract._digest([
                "v4", extract.SYSTEM, engine2.model, ["11", "12"], ("a", "b"), prompt,
                [mixed_prior, None],
            ])
            files = list((root2 / "verified" / "ledger-000001-2024").glob("*.json"))
            self.assertEqual([p.name for p in files], [f"{v4_digest}.json"])
            engine2_replay = self.new_engine(cache=root2, plans=root2 / "plans",
                                             ledgers=root2 / "ledgers")
            self.run_ledger(mixed_plans, engine2_replay)
            self.assertEqual(self.post.call_count, 1)
            self.assertEqual(engine2_replay.skipped, 1)

    def test_published_untyped_data_protected_from_reextract(self) -> None:
        company = CompanyConfig("000001", "测试公司", "org1", "szse", "A股")
        existing_plan = [dict(topic="项目", plan_summary="完成甲工程验收", source_page=1,
                              source_quote="完成甲工程验收", report_id="11",
                              report_year=2023, planning_year=2024)]
        save_json(self.root / "plans" / "000001.json", dict(
            schema_version="1.0", company=dict(code="000001", name="测试公司"),
            plans=existing_plan,
        ))
        before_bytes = (self.root / "plans" / "000001.json").read_bytes()
        manifest = {"reports": [
            {"announcement_id": "11", "sha256": "a"},
            {"announcement_id": "12", "sha256": "b"},
        ]}
        with patch.object(extract, "load_manifest", return_value=manifest):
            engine = self.new_engine(defer_state=True, max_cost_rmb="0")
        self.assertEqual(engine.published, {"11": "a", "12": "b"})
        plan_key = "plan-000001-2023"
        engine.state[plan_key] = ["11"]
        engine.state.setdefault("owned", {})[plan_key] = extract._digest(existing_plan)
        self.post.side_effect = AssertionError("已发布无分型计划不应重抽")
        self.use_contexts({"11": "完成甲工程验收"}, {})
        saved = extract_plans_for_company(engine, company, [self.before])
        self.post.assert_not_called()
        self.assertEqual(engine.skipped, 1)
        self.assertEqual(saved, existing_plan)
        self.assertEqual((self.root / "plans" / "000001.json").read_bytes(), before_bytes)

        ledger_data = self.ledger_payload("达标")
        save_json(self.root / "ledgers" / "2024.json", ledger_data)
        ledger_bytes = (self.root / "ledgers" / "2024.json").read_bytes()
        existing_company = ledger_data["companies"][0]
        stage_key = "ledger-000001-2024"
        engine.state[stage_key] = ["11", "12"]
        engine.state.setdefault("owned", {})[stage_key] = extract._digest(existing_company)
        self.run_ledger([self.plan(1, "完成甲工程验收")], engine)
        self.post.assert_not_called()
        self.assertEqual(engine.skipped, 2)
        self.assertEqual((self.root / "ledgers" / "2024.json").read_bytes(), ledger_bytes)

    def _publish_case(self, base: Path, *, verify_code: int = 0,
                      build_error: Exception | None = None,
                      fault_at: int | None = None) -> tuple[Any, Any, Any]:
        project, stage, cache, targets = (base / name for name in
                                          ("project", "stage", "cache", "targets"))
        for directory in (
            project / "web/src", project / "web/node_modules",
            project / "web/dist", project / "src/bingduoduo",
            stage / "plans", stage / "ledgers",
            targets / "plans", targets / "ledgers", targets / "webdata", cache,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        for name in ("index.html", "package.json", "tsconfig.json",
                     "vite.config.ts", "build-offline.mjs"):
            (project / "web" / name).write_text("template", encoding="utf-8")
        (project / "web/src/main.ts").write_text("// src", encoding="utf-8")
        (project / "src/bingduoduo/__init__.py").write_text("", encoding="utf-8")
        target_config = targets / "companies.json"
        target_config.write_text('{"old":"config"}\n', encoding="utf-8")
        target_manifest = targets / "reports.json"
        target_manifest.write_text('{"old":"reports"}\n', encoding="utf-8")
        target_index = targets / "sections.json"
        target_index.write_text('{"old":"sections"}\n', encoding="utf-8")
        target_plans = targets / "plans"
        (target_plans / "old.json").write_text('{"old":"plan"}\n', encoding="utf-8")
        target_ledgers = targets / "ledgers"
        (target_ledgers / "old.json").write_text('{"old":"ledger"}\n', encoding="utf-8")
        target_webdata = targets / "webdata"
        (target_webdata / "manifest.json").write_text('{"old":"web"}\n', encoding="utf-8")
        target_dist = project / "web/dist"
        (target_dist / "index.html").write_text("old dist", encoding="utf-8")
        target_html = project / "饼多多.html"
        target_html.write_text("old html", encoding="utf-8")
        target_state = cache / "extract_state.json"
        (stage / "companies.json").write_text('{"new":"config"}\n', encoding="utf-8")
        (stage / "reports.json").write_text('{"new":"reports"}\n', encoding="utf-8")
        (stage / "sections.json").write_text('{"new":"sections"}\n', encoding="utf-8")
        (stage / "plans/new.json").write_text('{"new":"plan"}\n', encoding="utf-8")
        (stage / "ledgers/new.json").write_text('{"new":"ledger"}\n', encoding="utf-8")
        target_paths = [
            target_config, target_manifest, target_index, target_plans,
            target_ledgers, target_webdata, target_dist, target_html, target_state,
        ]
        original = tree_state(target_paths)
        files = {"manifest.json": {"v": "new"}}
        journal = cache / "publish.json"

        def fake_write_shards(output: Path, written: dict[str, Any]) -> None:
            output = Path(output)
            output.mkdir(parents=True, exist_ok=True)
            for name, value in written.items():
                target = output / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

        def fake_run(command: list[str], cwd: Any = None, check: Any = None,
                     env: Any = None) -> None:
            if build_error is not None:
                raise build_error
            web_dir = Path(cwd)
            dist = web_dir / "dist"
            dist.mkdir(parents=True, exist_ok=True)
            (dist / "index.html").write_text("new dist", encoding="utf-8")
            for name, value in files.items():
                target = dist / "data" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            (stage / "饼多多.html").write_text("new html", encoding="utf-8")

        engine = SimpleNamespace(state={"version": "new"}, plans=stage / "plans",
                                 ledgers=stage / "ledgers")
        error: Exception | None = None
        code = None
        exchanges: list[Path] = []
        faulted = [False]
        with ExitStack() as stack:
            for attribute, value in (
                ("ROOT", project), ("CONFIG_PATH", target_config),
                ("MANIFEST_PATH", target_manifest), ("SECTIONS_INDEX_PATH", target_index),
                ("CURATED_PLANS_DIR", target_plans), ("CURATED_LEDGERS_DIR", target_ledgers),
                ("WEB_DATA_PATH", target_webdata), ("CACHE_DIR", cache),
            ):
                stack.enter_context(patch.object(sync, attribute, value))
            stack.enter_context(patch.object(sync, "run_verify", Mock(return_value=verify_code)))
            stack.enter_context(patch.object(sync, "assemble_site_data", Mock(return_value={})))
            stack.enter_context(patch.object(sync, "shards", Mock(return_value=files)))
            stack.enter_context(patch.object(sync, "write_shards", side_effect=fake_write_shards))
            stack.enter_context(patch.object(sync, "bundle", Mock(return_value=files)))
            stack.enter_context(patch.object(sync.subprocess, "run", side_effect=fake_run))
            if fault_at is not None:
                real_exchange = publish._exchange

                def exchange_spy(source: Path, target: Path) -> None:
                    exchanges.append(Path(target))
                    if len(exchanges) == fault_at:
                        faulted[0] = True
                        raise OSError(f"注入交换故障 #{fault_at}")
                    return real_exchange(source, target)

                stack.enter_context(patch.object(publish, "_exchange", exchange_spy))
            try:
                code = sync._publish(stage, engine)
            except Exception as exc:  # noqa: BLE001 - 故障注入需要观察异常
                error = exc
        after = tree_state(target_paths)
        self.assertFalse(journal.exists())
        return code, error, (original, after, exchanges, faulted[0])

    def test_publish_fault_injections_leave_targets_untouched(self) -> None:
        # 校验失败和构建失败都在切换前中止。
        for label, options, expect_code, expect_error in (
            ("verify", dict(verify_code=1), 1, None),
            ("build", dict(build_error=RuntimeError("模拟构建失败")), None, RuntimeError),
        ):
            with self.subTest(label=label):
                code, error, states = self._publish_case(
                    self.root / f"publish-{label}", **options
                )
                original, after, exchanges, faulted = states
                self.assertEqual(code, expect_code)
                if expect_error:
                    self.assertIsInstance(error, expect_error)
                else:
                    self.assertIsNone(error)
                self.assertEqual(original, after)
                self.assertEqual(exchanges, [])
                self.assertFalse(faulted)
        # 在提交路径的不同位置注入交换故障：目标目录逐字节恢复零污染。
        for position in (1, 4, 8):
            with self.subTest(fault_at=position):
                code, error, states = self._publish_case(
                    self.root / f"publish-fault-{position}", fault_at=position
                )
                original, after, exchanges, faulted = states
                self.assertIsNone(code)
                self.assertIsInstance(error, OSError)
                self.assertTrue(faulted)
                self.assertGreaterEqual(len(exchanges), position)
                self.assertEqual(original, after)


if __name__ == "__main__":
    unittest.main()
