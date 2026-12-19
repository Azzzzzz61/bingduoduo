"""本地 Antigravity 代理批量抽取工作区（--agent-dir）离线单元测试。"""

from __future__ import annotations

import json
import os
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import Mock, patch

from bingduoduo import cli, extract, sync
from bingduoduo.agent_batch import ESCALATION_MODEL, RECOMMENDED_MODELS
from bingduoduo.config import CompanyConfig, load_json, save_json
from bingduoduo.extract import Engine, Row, extract_ledger_for_company_year, extract_plans_for_company
from bingduoduo.schemas import DEFERRED_SUMMARY


class AgentBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        self.agent_dir = self.root / "agent_batch"
        self.post = stack.enter_context(patch.object(extract.requests, "post"))
        self.company = CompanyConfig(
            code="000001", name="平安示例", org_id="org1", exchange="szse", market="A股",
        )
        self.before = dict(
            code="000001", year=2023, announcement_id="101", sha256="sha101",
            title="2023年年度报告", disclosure_date="2024-03-20",
        )
        self.after = dict(
            code="000001", year=2024, announcement_id="102", sha256="sha102",
            title="2024年年度报告", disclosure_date="2025-03-20",
        )
        self.before_text = "开工建设甲项目。持续完善服务体系。"
        self.after_text = "持续优化组织架构。甲项目已按期开工建设。"
        stack.enter_context(patch.object(
            extract, "build_plan_context",
            side_effect=lambda r: "=== PDF物理第 1 页 ===\n" + (
                self.before_text if r["announcement_id"] == "101" else self.after_text
            ),
        ))
        stack.enter_context(patch.object(
            extract, "build_result_context",
            return_value="=== PDF物理第 1 页 ===\n" + self.after_text,
        ))

        def document(report: Row) -> Any:
            page = Mock()
            page.get_text.return_value = (
                self.before_text if report["announcement_id"] == "101" else self.after_text
            )
            return nullcontext([page])

        stack.enter_context(patch.object(extract, "_open", side_effect=document))

    def new_engine(self, **kwargs: Any) -> Engine:
        defaults: dict[str, Any] = dict(
            cache=self.root / "cache",
            plans=self.root / "plans",
            ledgers=self.root / "ledgers",
            agent_dir=self.agent_dir,
        )
        defaults.update(kwargs)
        return Engine(**defaults)

    def test_zero_api_key_and_mutual_exclusion_with_dry_run(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(extract, "deepseek_settings", side_effect=AssertionError("不应读取 .env")):
                engine = self.new_engine()
        self.assertEqual(engine.model, "deepseek-flash")
        self.assertEqual(engine.settings["DEEPSEEK_API_KEY"], "")
        with self.assertRaises(ValueError):
            self.new_engine(dry_run=True)

    def test_plan_export_error_idempotency_escalation_and_verified_reuse(self) -> None:
        engine = self.new_engine()
        plans = extract_plans_for_company(engine, self.company, [self.before])
        self.assertEqual(plans, [])
        self.assertEqual(engine.agent_pending, {"plan-000001-2023": "plan"})
        task = load_json(self.agent_dir / "tasks/plan-000001-2023.json")
        self.assertEqual(task["recommended_agent_model"], RECOMMENDED_MODELS["plan"])
        self.assertEqual(task["escalation_agent_model"], ESCALATION_MODEL)
        self.post.assert_not_called()

        # 第一次提交编造原句，机器核验必须拦截并记录 attempt_count=1
        bad1 = {"plans": [{
            "topic": "甲项目", "plan_summary": "开工建设甲项目",
            "source_page": 1, "source_quote": "并不存在的原句", "target_type": "可验事项",
        }]}
        save_json(self.agent_dir / "responses/plan-000001-2023.json",
                  {"digest": task["digest"], "agent_model": "Gemini Helium (High)", "response": bad1})
        engine = self.new_engine()
        extract_plans_for_company(engine, self.company, [self.before])
        err1 = load_json(self.agent_dir / "errors/plan-000001-2023.json")
        self.assertEqual(err1["attempt_count"], 1)
        self.assertFalse(err1["escalate_to_neon"])

        # 未修改回包重复运行，不误增 attempt_count
        engine = self.new_engine()
        extract_plans_for_company(engine, self.company, [self.before])
        err1_again = load_json(self.agent_dir / "errors/plan-000001-2023.json")
        self.assertEqual(err1_again["attempt_count"], 1)

        # 提交新的错误回包（第 2 次失败），自动标记升级 Neon
        bad2 = {"plans": [{
            "topic": "甲项目", "plan_summary": "开工建设甲项目",
            "source_page": 1, "source_quote": "另一个不存在原句", "target_type": "可验事项",
        }]}
        save_json(self.agent_dir / "responses/plan-000001-2023.json",
                  {"digest": task["digest"], "agent_model": "Gemini Helium (High)", "response": bad2})
        engine = self.new_engine()
        extract_plans_for_company(engine, self.company, [self.before])
        err2 = load_json(self.agent_dir / "errors/plan-000001-2023.json")
        self.assertEqual(err2["attempt_count"], 2)
        self.assertTrue(err2["escalate_to_neon"])
        self.assertEqual(err2["next_agent_model"], ESCALATION_MODEL)

        # 提交合规回包，通过严格核验并落盘标准 verified/ 断点、清理 tasks 与 errors
        good = {"plans": [
            {"topic": "甲项目", "plan_summary": "开工建设甲项目",
             "source_page": 1, "source_quote": "开工建设甲项目", "target_type": "可验事项"},
            {"topic": "服务体系", "plan_summary": "持续完善服务体系",
             "source_page": 1, "source_quote": "持续完善服务体系", "target_type": "方向表述"},
        ]}
        save_json(self.agent_dir / "responses/plan-000001-2023.json",
                  {"digest": task["digest"], "agent_model": "Gemini Helium (High)", "response": good})
        engine = self.new_engine()
        plans = extract_plans_for_company(engine, self.company, [self.before])
        self.assertEqual(len(plans), 2)
        self.assertEqual(engine.passed, 1)
        self.assertFalse((self.agent_dir / "tasks/plan-000001-2023.json").exists())
        self.assertFalse((self.agent_dir / "errors/plan-000001-2023.json").exists())
        verified_files = list((self.root / "cache/verified/plan-000001-2023").glob("*.json"))
        self.assertEqual(len(verified_files), 1)
        self.assertEqual(load_json(verified_files[0])["agent_model"], "Gemini Helium (High)")

        # 切回非 agent_dir API 引擎，可 100% 复用标准断点、零 HTTP 请求
        with patch.object(extract, "deepseek_settings", return_value={
            "DEEPSEEK_MODEL": "deepseek-flash", "DEEPSEEK_API_KEY": "mock",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
        }):
            api_engine = Engine(cache=self.root / "cache", plans=self.root / "plans",
                                ledgers=self.root / "ledgers", max_cost_rmb="0")
            reused = extract_plans_for_company(api_engine, self.company, [self.before])
        self.assertEqual(len(reused), 2)
        self.assertEqual(api_engine.skipped, 1)
        self.post.assert_not_called()

    def test_stale_envelope_digest_and_malformed_json(self) -> None:
        engine = self.new_engine()
        extract_plans_for_company(engine, self.company, [self.before])
        # 过期 digest 视为未提交，重新导出任务且不报错
        save_json(self.agent_dir / "responses/plan-000001-2023.json",
                  {"digest": "stale-digest", "response": {"plans": []}})
        engine = self.new_engine()
        extract_plans_for_company(engine, self.company, [self.before])
        self.assertIn("plan-000001-2023", engine.agent_pending)
        self.assertNotIn("plan-000001-2023", engine.agent_errors)

        # 损坏 JSON 记录 JSON 错误码
        (self.agent_dir / "responses/plan-000001-2023.json").write_text("{broken", encoding="utf-8")
        engine = self.new_engine()
        extract_plans_for_company(engine, self.company, [self.before])
        self.assertEqual(engine.agent_errors["plan-000001-2023"]["error_code"], "JSON")

    def test_core_only_ledger_skips_directional_and_exports_hard_targets(self) -> None:
        # 1) 纯方向性年度在代理模式下仍由 Python 零调用直接落盘，不导出 ledger 任务
        pure_plan = [{
            "topic": "服务体系", "plan_summary": "持续完善服务体系",
            "source_page": 1, "source_quote": "持续完善服务体系",
            "report_id": "101", "report_year": 2023, "planning_year": 2024,
            "target_type": "方向表述",
        }]
        engine = self.new_engine()
        extract_ledger_for_company_year(engine, self.before, self.after, pure_plan)
        self.assertEqual(engine.directional_years, 1)
        self.assertEqual(engine.agent_pending, {})
        self.assertFalse((self.agent_dir / "tasks/ledger-000001-2024.json").exists())
        ledger = load_json(engine.ledgers / "2024.json")
        self.assertEqual(ledger["companies"][0]["items"][0]["actual"], DEFERRED_SUMMARY)

        # 2) 含硬目标年度导出 ledger 任务（推荐 Gemini Helium XHigh），提交正确回包后自动合并延后方向项
        mixed_plans = [
            {
                "topic": "甲项目", "plan_summary": "开工建设甲项目",
                "source_page": 1, "source_quote": "开工建设甲项目",
                "report_id": "101", "report_year": 2023, "planning_year": 2024,
                "target_type": "可验事项",
            },
            pure_plan[0],
        ]
        engine = self.new_engine(cache=self.root / "cache2", ledgers=self.root / "ledgers2")
        extract_ledger_for_company_year(engine, self.before, self.after, mixed_plans)
        self.assertEqual(engine.agent_pending, {"ledger-000001-2024": "ledger"})
        task = load_json(self.agent_dir / "tasks/ledger-000001-2024.json")
        self.assertEqual(task["recommended_agent_model"], RECOMMENDED_MODELS["ledger"])

        good_ledger = {
            "items": [{
                "id": "000001-2024-01",
                "metric": "甲项目",
                "target": "开工建设甲项目",
                "actual": "甲项目已按期开工建设",
                "status": "达标",
                "target_type": "可验事项",
                "counts_in_summary": True,
                "parent_id": None,
                "evaluation": None,
                "result_page": 1,
                "result_quote": "甲项目已按期开工建设",
            }],
            "target_shift": {
                "topic": "项目与组织",
                "summary": "从项目建设转向组织优化",
                "question": "后续如何检验组织优化成效？",
                "before_page": 1,
                "before_quote": "开工建设甲项目",
                "next_page": 1,
                "next_quote": "持续优化组织架构",
            },
        }
        save_json(self.agent_dir / "responses/ledger-000001-2024.json",
                  {"digest": task["digest"], "agent_model": "Gemini Helium (XHigh)", "response": good_ledger})
        engine = self.new_engine(cache=self.root / "cache2", ledgers=self.root / "ledgers2")
        extract_ledger_for_company_year(engine, self.before, self.after, mixed_plans)
        self.assertEqual(engine.passed, 1)
        self.assertEqual(engine.agent_pending, {})
        merged = load_json(self.root / "ledgers2/2024.json")["companies"][0]["items"]
        self.assertEqual([x["id"] for x in merged], ["000001-2024-01", "000001-2024-02"])
        self.assertEqual(merged[0]["status"], "达标")
        self.assertEqual(merged[1]["actual"], DEFERRED_SUMMARY)

    def test_sync_exit_codes_and_cli_flags(self) -> None:
        parser = cli.build_parser()
        parsed = parser.parse_args(["sync", "--pilot", "--agent-dir", str(self.agent_dir), "--no-publish"])
        self.assertEqual(parsed.agent_dir, str(self.agent_dir))
        self.assertTrue(parsed.no_publish)

        cfg = Mock(companies=(self.company,))
        rows = [self.before, self.after]
        with ExitStack() as stack:
            stack.enter_context(patch.object(sync, "CACHE_DIR", self.root / "cache3"))
            stack.enter_context(patch.object(sync, "CURATED_PLANS_DIR", self.root / "curated_plans"))
            stack.enter_context(patch.object(sync, "CURATED_LEDGERS_DIR", self.root / "curated_ledgers"))
            (self.root / "curated_plans").mkdir()
            (self.root / "curated_ledgers").mkdir()
            stack.enter_context(patch.object(sync, "load_config", return_value=cfg))
            stack.enter_context(patch.object(sync, "merge_companies"))
            stack.enter_context(patch.object(sync, "_source_snapshot", return_value={}))
            stack.enter_context(patch.object(sync, "_scan", return_value=rows))
            stack.enter_context(patch.object(sync, "_coverage"))
            pub = stack.enter_context(patch.object(sync, "_publish", return_value=0))
            stack.enter_context(patch.object(extract, "load_manifest", return_value={"reports": []}))

            # 第 1 轮：待抽 2 份 plan（不导出依赖未完成 plan 的 ledger），返回退出码 3 且不发布
            rc1 = sync.run_sync(pilot=True, agent_dir=self.agent_dir, publish=True)
            self.assertEqual(rc1, 3)
            pub.assert_not_called()
            st1 = load_json(self.agent_dir / "status.json")
            self.assertFalse(st1["ready_to_publish"])
            self.assertEqual(st1["pending_plan"], ["plan-000001-2023", "plan-000001-2024"])
            self.assertEqual(st1["pending_ledger"], [])

            # 写入 2 份纯方向 plan 回包
            save_json(self.agent_dir / "responses/plan-000001-2023.json", {"plans": [{
                "topic": "服务体系", "plan_summary": "持续完善服务体系",
                "source_page": 1, "source_quote": "持续完善服务体系", "target_type": "方向表述",
            }]})
            save_json(self.agent_dir / "responses/plan-000001-2024.json", {"plans": [{
                "topic": "组织优化", "plan_summary": "持续优化组织架构",
                "source_page": 1, "source_quote": "持续优化组织架构", "target_type": "方向表述",
            }]})

            # 第 2 轮（--no-publish）：2 份 plan 通过 + 2024 纯方向账本零调用自动落盘 → ready_to_publish=True，返回 0 但不发布
            rc2 = sync.run_sync(pilot=True, agent_dir=self.agent_dir, publish=False)
            self.assertEqual(rc2, 0)
            pub.assert_not_called()
            st2 = load_json(self.agent_dir / "status.json")
            self.assertTrue(st2["ready_to_publish"])
            self.assertEqual(st2["directional_years"], 1)

            # 第 3 轮（允许发布）：全部复用断点，自动触发 _publish 返回 0
            rc3 = sync.run_sync(pilot=True, agent_dir=self.agent_dir, publish=True)
            self.assertEqual(rc3, 0)
            pub.assert_called_once()

    def test_batch4_layout_and_identity_regression(self) -> None:
        from bingduoduo import collect, sections

        # 1) 全角简称与带明确年份的「YYYY年年报」身份校验
        pages = [Mock(get_text=Mock(return_value="京东方科技集团股份有限公司2025年年度报告全文"))] + [
            Mock(get_text=Mock(return_value="正文")) for _ in range(8)
        ] + [Mock(get_text=Mock(return_value="股票代码 000725 股票简称 京东方A"))]
        self.assertEqual(
            collect._check_identity(pages, {"code": "000725", "company": "京东方Ａ", "year": 2025, "title": "2025年年度报告"}),
            10,
        )
        ccb_pages = [Mock(get_text=Mock(return_value="2022年年报 中国建设银行股份有限公司"))] + [
            Mock(get_text=Mock(return_value="601939 建设银行")) for _ in range(9)
        ]
        self.assertEqual(
            collect._check_identity(ccb_pages, {"code": "601939", "company": "建设银行", "year": 2022, "title": "建设银行2022年年报"}),
            10,
        )

        # 2) 新版标题与切片规则识别（年度展望 / 新年度经营计划 / 经营业绩回顾及展望 / 独立展望页过滤远早孤立经营计划）
        self.assertEqual(sections.classify_heading("2025 年展望"), "outlook")
        self.assertEqual(sections.classify_heading("（三）新年度经营计划"), "plan")
        self.assertTrue(sections._MAJOR_MDNA_RE.fullmatch("经营业绩回顾及展望"))
        self.assertTrue(sections._MAJOR_MDNA_RE.fullmatch("5管理层讨论与分析"))
        lines = [
            (82, "业务回顾", [40.0, 50.0, 100.0, 60.0]),
            (82, "经营计划", [140.0, 575.0, 200.0, 585.0]),
            (82, "资源配置", [210.0, 575.0, 270.0, 585.0]),
            (125, "展望", [40.0, 60.0, 90.0, 80.0]),
            (125, "2023年，本集团将坚持稳中求进总基调。", [40.0, 120.0, 400.0, 135.0]),
        ]
        tracks = sections.resolve_section_ranges(lines, outlook_pages={125})
        self.assertNotIn(1, tracks)
        self.assertIn(3, tracks)
        self.assertIn(4, tracks)


if __name__ == "__main__":
    unittest.main()
