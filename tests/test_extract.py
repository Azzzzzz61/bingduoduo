"""模拟付费接口，证据取自本地真实年报。写入范围仅限临时目录。"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import fitz
import requests

from bingduoduo.collect import lookup_company
from bingduoduo.config import (
    CURATED_LEDGERS_DIR,
    PILOT_PATH,
    deepseek_settings,
    load_config,
    load_json,
    load_manifest,
    pdf_path_for,
)
from bingduoduo.extract import (
    Engine,
    Row,
    extract_ledger_for_company_year,
    extract_plans_for_company,
)
from bingduoduo.sections import (
    build_plan_context,
    build_result_context,
    classify_heading,
)
from bingduoduo.sync import _process, merge_companies


def response(data: Row) -> Mock:
    result = Mock(status_code=200)
    result.json.return_value = {
        "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        "choices": [{"message": {"content": json.dumps(data, ensure_ascii=False)}}],
    }
    return result


class ExtractTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(
            os.environ,
            DEEPSEEK_API_KEY="test-key",
            DEEPSEEK_MODEL="deepseek-chat",
            DEEPSEEK_BASE_URL="https://api.deepseek.com",
        )
        env.start()
        self.addCleanup(env.stop)
        post = patch("bingduoduo.extract.requests.post")
        self.post = post.start()
        self.addCleanup(post.stop)
        self.engine = Engine(cache=self.root, plans=self.root / "plans", ledgers=self.root / "ledgers")
        data = load_json(CURATED_LEDGERS_DIR / "2024.json")
        self.entry = next(c for c in data["companies"] if c["code"] == "000002")
        self.company = load_config().by_code()[self.entry["code"]]
        by_id = {r["announcement_id"]: r for r in load_manifest()["reports"]}
        self.before = by_id[self.entry["plan_report_id"]]
        self.after = by_id[self.entry["result_report_id"]]
        item = self.entry["items"][0]
        item.update(target_type="数值", counts_in_summary=True, parent_id=None, status="未达标",
                    evaluation=dict(kind="scale", operator=">=", target_value=1071.8,
                                    actual_value=1022.7, unit="万平方米", is_approx=False, is_expired=True))
        self.plan = {
            "topic": item["metric"],
            "plan_summary": item["target"],
            "source_page": item["plan_page"],
            "source_quote": item["plan_quote"],
        }

    def run_plan(self) -> list[Row]:
        return extract_plans_for_company(self.engine, self.company, [self.before])

    def test_env(self) -> None:
        path = self.root / "settings.fixture"
        path.write_text('# 测试\nDEEPSEEK_API_KEY="file-key"\n', encoding="utf-8")
        self.assertEqual(deepseek_settings(path)["DEEPSEEK_API_KEY"], "test-key")
        del os.environ["DEEPSEEK_API_KEY"]
        self.assertEqual(deepseek_settings(path)["DEEPSEEK_API_KEY"], "file-key")
        path.unlink()
        with self.assertRaisesRegex(ValueError, "缺少 DEEPSEEK_API_KEY"):
            deepseek_settings(path)
        self.assertNotIn("test-key", repr(self.engine))

    def test_pilot_coverage_and_deduplication(self) -> None:
        companies = load_config(PILOT_PATH).companies
        self.assertEqual(len({c.code for c in companies}), 40)
        dest = self.root / "companies.json"
        merge_companies(companies * 2, dest)
        merged = load_config(dest)
        self.assertEqual(len(merged.companies), 240)
        self.assertEqual(
            set(merged.by_code()), set(load_config().by_code()) | {c.code for c in companies}
        )

    def test_exchange_confirmation(self) -> None:
        stock = Mock()
        stock.json.return_value = [
            {
                "category": "A股",
                "code": "920001",
                "zwjc": "纬达光电",
                "orgId": "9900037542",
                "delisted": "false",
            }
        ]
        ann = Mock()
        ann.json.return_value = {
            "announcements": [{"secCode": "920001", "orgId": "9900037542", "pageColumn": "BJS"}]
        }
        self.post.side_effect = [stock, ann]
        self.assertEqual(lookup_company("920001").exchange, "bse")

    def test_context_and_dry_run(self) -> None:
        for title in ("（2）下年度工作安排", "经营计划", "公司未来发展的展望", "一、发展战略"):
            self.assertIsNotNone(classify_heading(title))
        self.assertIn("=== PDF物理第 30 页 ===", build_plan_context(self.before))
        actual = build_result_context(self.after)
        self.assertIn("=== PDF物理第 20 页 ===", actual)
        self.assertLessEqual(len(actual), 30000)
        self.engine.dry_run = True
        _process(self.engine, self.company, [self.before, self.after])
        self.assertGreater(self.engine.inputs, 0)
        self.assertFalse(list(self.root.iterdir()))
        self.post.assert_not_called()

    def test_consolidated_income_context(self) -> None:
        context = build_result_context(self.after, include_income=True)
        self.assertTrue(context.startswith("=== PDF物理第 155 页 ==="))
        self.assertIn("一、营业总收入", context)
        self.assertIn("四、净(亏损)/利润", "".join(context.split()))
        self.assertNotIn("=== PDF物理第 157 页 ===", context)
        self.assertLessEqual(len(context), 30000)
        report = next(
            r for r in load_manifest()["reports"] if r["code"] == "002273" and r["year"] == 2024
        )
        context = build_result_context(report, include_income=True)
        self.assertIn("=== PDF物理第 107 页 ===", context)
        self.assertIn("=== PDF物理第 108 页 ===", context)
        self.assertIn("五、净利润", "".join(context.split()))

    def test_pass_and_skip_even_without_state(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        saved = self.run_plan()
        self.assertEqual(saved, load_json(self.engine.plans / "000002.json")["plans"])
        self.assertEqual(saved[0]["report_id"], self.before["announcement_id"])
        args = self.post.call_args.kwargs["json"]
        self.assertEqual(args["temperature"], 0)
        self.assertEqual(args["response_format"], {"type": "json_object"})
        self.post.reset_mock()
        self.engine.state.clear()
        self.assertEqual(self.run_plan(), saved)
        self.assertTrue(self.engine.skip("plan-000002-2023", ["123"], ["456"]))
        self.post.assert_not_called()

    def test_quote_repair_and_usage(self) -> None:
        self.post.side_effect = [
            response({"plans": [dict(self.plan, source_quote="错引")]}),
            response({"plans": [self.plan]}),
        ]
        self.assertTrue(self.run_plan())
        self.assertIn("未命中", self.post.call_args.kwargs["json"]["messages"][-1]["content"])
        self.assertEqual((self.engine.repaired, self.engine.inputs, self.engine.outputs), (1, 200, 100))

    def test_retry_reports_all_quote_differences(self) -> None:
        quote = self.plan["source_quote"]
        self.post.side_effect = [
            response({"plans": [
                dict(self.plan, source_quote=quote.replace("万平方米", "万平方千米")),
                dict(self.plan, source_quote=quote.replace("集团", "集体")),
                {},
            ]}),
            response({"plans": [self.plan]}),
        ]
        self.assertTrue(self.run_plan())
        retry = self.post.call_args.kwargs["json"]
        self.assertEqual(retry["temperature"], 0.15)
        feedback = retry["messages"][-1]["content"]
        for text in ("计划第1条", "计划第2条", "万平方千米", "万平方米", "第41字处", "集体", "集团", "plans[2]"):
            self.assertIn(text, feedback)

    def test_correct_adjacent_pages_without_retry(self) -> None:
        page = self.plan["source_page"]
        self.post.return_value = response({"plans": [
            dict(self.plan, source_page=page + delta,
                 source_quote=self.plan["source_quote"].replace("集团", "集\n团"))
            for delta in (-1, 1)
        ]})
        # 两个错页都必须在实际输入内，才能执行相邻页纠偏。
        with fitz.open(pdf_path_for(self.before["announcement_id"])) as doc:
            context = f"=== PDF物理第 {page - 1} 页 ===\n{doc[page-2].get_text()}\n"
        context += build_plan_context(self.before)
        with patch("bingduoduo.extract.build_plan_context", return_value=context):
            self.assertEqual([p["source_page"] for p in self.run_plan()], [page, page])
        self.assertEqual(self.post.call_count, 1)

    def test_reject_exact_pdf_quote_outside_input(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        page = self.plan["source_page"]
        for context in (f"=== PDF物理第 {page} 页 ===\n截断", f"=== PDF物理第 {page + 1} 页 ===\n"):
            with patch("bingduoduo.extract.build_plan_context", return_value=context):
                self.assertFalse(self.run_plan())
        self.post.return_value = response({"plans": [dict(self.plan, source_page=page - 1)]})
        self.assertFalse(self.run_plan())
        self.assertEqual(self.engine.isolated, 3)

    def test_manual_edit_survives_force(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        original = self.run_plan()
        original[0]["locked"] = True
        path = self.engine.plans / "000002.json"
        data = load_json(path)
        data["plans"] = original
        path.write_text(json.dumps(data), encoding="utf-8")
        self.engine.force = True
        self.assertEqual(self.run_plan(), original)
        self.assertEqual(load_json(path), data)
        self.assertTrue((self.root / "candidates/plan-000002-2023.json").exists())

    def test_no_repair_outside_slice_or_two_pages_away(self) -> None:
        page = self.plan["source_page"]
        self.post.return_value = response({"plans": [
            dict(self.plan, source_page=page - 1), dict(self.plan, source_page=page - 2)
        ]})
        with patch("bingduoduo.extract.build_plan_context", return_value="无对应切片"):
            self.assertFalse(self.run_plan())
        self.assertEqual(self.engine.isolated, 1)
        feedback = self.post.call_args.kwargs["json"]["messages"][-1]["content"]
        self.assertIn("计划第1条", feedback)
        self.assertIn("计划第2条", feedback)

    def test_v2_rejects_old_fields_and_model_progress(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        plans = self.run_plan()
        item = self.entry["items"][0]
        old = {k: v for k, v in item.items()
               if k not in ("target_type", "counts_in_summary", "parent_id", "evaluation")}
        self.post.side_effect = [
            response({"items": [x], "target_shift": self.entry["target_shift"]})
            for x in (old, dict(item, ratio=0.95), item)
        ]
        extract_ledger_for_company_year(self.engine, self.before, self.after, plans)
        saved = load_json(self.engine.ledgers / "2024.json")
        self.assertEqual(saved["schema_version"], "2.0")
        self.assertEqual(self.engine.repaired, 1)
        self.assertIn("target_type", self.post.call_args.kwargs["json"]["messages"][1]["content"])

    def test_cache_rechecks_model_fingerprint(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        self.run_plan()
        self.engine.model = "另一个模型"
        self.engine.plans = self.root / "new_version"
        self.run_plan()
        self.assertEqual(self.post.call_count, 2)

    def test_ledger_adjacent_pages_use_separate_reports(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        plans = self.run_plan()
        item = self.entry["items"][0]
        shift = self.entry["target_shift"]
        self.post.return_value = response({
            "items": [dict(item, plan_page=item["plan_page"] + 1, result_page=item["result_page"] + 1)],
            "target_shift": dict(shift, before_page=shift["before_page"] + 1,
                                 next_page=shift["next_page"] + 1),
        })
        extract_ledger_for_company_year(self.engine, self.before, self.after, plans)
        self.assertEqual(self.post.call_count, 2)
        saved = load_json(self.engine.ledgers / "2024.json")["companies"][0]
        self.assertEqual(saved["items"], [item])
        self.assertEqual(saved["target_shift"], shift)

    def test_resume_and_revision(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        original = self.run_plan()
        self.engine.plans = self.root / "restart"
        self.assertEqual(self.run_plan(), original)
        self.assertEqual(self.post.call_count, 1)
        # 模拟同一份内容由新的公告 ID 重新披露。
        revised = dict(self.before, announcement_id="999")
        with (
            patch("bingduoduo.extract.build_plan_context", return_value=build_plan_context(self.before)),
            patch(
                "bingduoduo.extract.pdf_path_for",
                return_value=pdf_path_for(self.before["announcement_id"]),
            ),
        ):
            updated = extract_plans_for_company(self.engine, self.company, [revised])
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual([p["report_id"] for p in updated], ["999"])

    def test_isolate_bad_page_empty_quote_and_schema(self) -> None:
        self.post.side_effect = [
            response({"plans": [{}]}),
            response({"plans": [dict(self.plan, source_quote="  ")]}),
            response({"plans": [dict(self.plan, source_page=9999)]}),
        ]
        self.assertFalse(self.run_plan())
        queue = load_json(self.root / "review_queue/plan-000002-2023.json")
        self.assertEqual(len(queue["attempts"]), 3)
        self.assertIn("越界", queue["attempts"][-1]["error"])
        self.assertFalse(self.engine.plans.exists())
        self.assertFalse(self.engine.state)

    def test_ledger_repair_both_versions_and_skip(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        plans = self.run_plan()
        valid = {"items": self.entry["items"][:1], "target_shift": self.entry["target_shift"]}
        self.post.side_effect = [
            response(dict(valid, target_shift=dict(valid["target_shift"], next_page=9999))),
            response(dict(valid, items=[dict(valid["items"][0], result_quote="错引")])),
            response(valid),
        ]
        for _ in range(2):
            extract_ledger_for_company_year(self.engine, self.before, self.after, plans)
        self.assertEqual(self.post.call_count, 4)
        self.assertEqual(
            load_json(self.engine.ledgers / "2024.json")["companies"][0]["items"], valid["items"]
        )
        self.assertEqual(self.engine.repaired, 1)
        self.assertFalse(
            self.engine.skip(
                "ledger-000002-2024",
                self.engine.state["ledger-000002-2024"],
                [self.entry["plan_report_id"], "999"],
            )
        )

    @patch("bingduoduo.extract.time.sleep")
    def test_timeout_backoff_and_secret(self, sleep: Mock) -> None:
        self.post.side_effect = requests.Timeout("test-key")
        with self.assertRaises(RuntimeError) as error:
            self.engine.chat([])
        self.assertNotIn("test-key", str(error.exception))
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2])

    def test_company_batch_rejects_misaligned_ledger(self) -> None:
        shift = self.entry["target_shift"]
        next_plan = dict(self.plan, source_page=shift["next_page"], source_quote=shift["next_quote"])
        invalid = {"items": [dict(self.entry["items"][0], id="错序")], "target_shift": shift}
        self.post.side_effect = [
            response({"plans": [self.plan]}),
            response({"plans": [next_plan]}),
            *[response(invalid) for _ in range(3)],
        ]
        _process(self.engine, self.company, [self.before, self.after])
        self.assertEqual((self.engine.passed, self.engine.isolated), (2, 1))
        self.assertTrue((self.root / "review_queue/ledger-000002-2024.json").exists())
        self.assertFalse(self.engine.ledgers.exists())

    def test_force_failure_preserves_existing_file(self) -> None:
        self.post.return_value = response({"plans": [self.plan]})
        previous = self.run_plan()
        self.engine.force = True
        self.post.return_value = response({"plans": []})
        self.assertEqual(self.run_plan(), previous)
        self.assertEqual(load_json(self.engine.plans / "000002.json")["plans"], previous)
        self.assertEqual(self.engine.isolated, 1)

    def test_plan_rules_contains_pseudo_numeric_counterexamples(self) -> None:
        from bingduoduo.extract import PLAN_RULES

        for snippet in (
            "严禁标数值",
            "建设/技改/投产",
            "一期/二期",
            "战略代号",
            "思元220",
            "633战略",
            "行业前五",
            "零事故",
            "缺少当年明确量化基准线",
            "跑赢行业平均",
            "高于近三年均值",
        ):
            self.assertIn(snippet, PLAN_RULES)
