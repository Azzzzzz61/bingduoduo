"""饼多多数据管道、Schema 约束与构建产物自动化测试。"""

from __future__ import annotations

import copy
import unittest

from jsonschema import ValidationError

from bingduoduo.build import assemble_site_data, compute_ledger_stats
from bingduoduo.config import (
    CONFIG_PATH,
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    load_config,
    load_json,
    load_manifest,
)
from bingduoduo.schemas import (
    LEDGER_STATUSES,
    validate_companies_config,
    validate_ledger_file,
    validate_plan_file,
)
from bingduoduo.verify import run_verify

BASELINE = {"000002", "600048", "001979", "601155", "002244"}


class SchemaAndDataTests(unittest.TestCase):
    def test_companies_config_is_valid(self) -> None:
        raw = load_json(CONFIG_PATH)
        validate_companies_config(raw)
        self.assertTrue(BASELINE <= {c["code"] for c in raw["companies"]})

    def test_market_and_cap_tier(self) -> None:
        raw = load_json(CONFIG_PATH)
        company = raw["companies"][0]
        for key, values in (
            ("market", ["A股", "港股", "美股", "日股", "欧股"]),
            ("cap_tier", ["大盘", "中盘", "小盘"]),
        ):
            for value in values:
                company[key] = value
                validate_companies_config(raw)
            company[key] = "未知"
            with self.assertRaises(ValidationError):
                validate_companies_config(raw)
            del company[key]
            with self.assertRaises(ValidationError):
                validate_companies_config(raw)
            company[key] = values[0]

    def test_rates(self) -> None:
        for statuses, delivery, quantified in [
            ([], None, 0.0),
            (["方向性", "未到期", "待核实"], None, 0.6667),
            (["达标", "达标", "部分兑现", "方向性"], 0.8333, 0.75),
            (["未达标"], 0.0, 1.0),
        ]:
            stats = compute_ledger_stats([{"status": s} for s in statuses])
            self.assertEqual(stats["delivery_rate"], delivery)
            self.assertEqual(stats["quantified_rate"], quantified)

    def test_all_plan_files_are_valid(self) -> None:
        plan_files = sorted(CURATED_PLANS_DIR.glob("*.json"))
        self.assertEqual({p.stem for p in plan_files}, set(load_config().by_code()))
        total = 0
        for path in plan_files:
            data = load_json(path)
            validate_plan_file(data)
            if path.stem in BASELINE:
                total += sum(p["report_year"] <= 2025 for p in data["plans"])
        self.assertEqual(total, 81)

    def test_all_ledgers_are_valid(self) -> None:
        ledger_files = sorted(CURATED_LEDGERS_DIR.glob("*.json"))
        self.assertEqual([p.stem for p in ledger_files[:4]], ["2022", "2023", "2024", "2025"])
        total = 0
        for path in ledger_files:
            ledger = load_json(path)
            validate_ledger_file(ledger)
            if ledger["execution_year"] <= 2025:
                self.assertEqual({c["code"] for c in ledger["companies"]}, set(load_config().by_code()))
                total += sum(len(c["items"]) for c in ledger["companies"] if c["code"] in BASELINE)
        self.assertEqual(total, 180)

    def test_ledger_rejects_unknown_status(self) -> None:
        ledger = copy.deepcopy(load_json(CURATED_LEDGERS_DIR / "2024.json"))
        ledger["companies"][0]["items"][0]["status"] = "随便编的状态"
        with self.assertRaises(ValidationError):
            validate_ledger_file(ledger)

    def test_ledger_requires_result_evidence_for_resolved_status(self) -> None:
        ledger = copy.deepcopy(load_json(CURATED_LEDGERS_DIR / "2024.json"))
        item = ledger["companies"][0]["items"][0]
        item["status"] = "未达标"
        item["result_page"] = None
        item["result_quote"] = None
        with self.assertRaises(ValueError):
            validate_ledger_file(ledger)

    def test_ledger_rejects_half_result_evidence(self) -> None:
        ledger = copy.deepcopy(load_json(CURATED_LEDGERS_DIR / "2024.json"))
        item = ledger["companies"][0]["items"][0]
        item["status"] = "待核实"
        item["result_page"] = 10
        item["result_quote"] = None
        with self.assertRaises(ValueError):
            validate_ledger_file(ledger)

    def test_compute_ledger_stats_counts_all_statuses(self) -> None:
        items = [
            {"status": "达标"},
            {"status": "部分兑现"},
            {"status": "未达标"},
            {"status": "方向性"},
            {"status": "待核实"},
        ]
        stats = compute_ledger_stats(items)
        self.assertEqual(stats["total"], 5)
        self.assertEqual(stats["resolved"], 3)
        self.assertEqual(stats["directional"], 1)
        self.assertAlmostEqual(stats["resolved_ratio"], 0.6)
        self.assertEqual(set(stats["status_counts"].keys()), set(LEDGER_STATUSES))

    def test_assemble_site_data_matches_expected_totals(self) -> None:
        payload = assemble_site_data()
        cfg = load_config()
        self.assertEqual(payload["summary"]["company_count"], len(cfg.companies))
        self.assertEqual(payload["summary"]["report_count"], len(load_manifest()["reports"]))
        self.assertEqual(payload["summary"]["plan_count"], sum(
            len(load_json(p)["plans"]) for p in CURATED_PLANS_DIR.glob("*.json")))
        self.assertEqual(payload["summary"]["ledger_item_count"], sum(
            len(c["items"]) for p in CURATED_LEDGERS_DIR.glob("*.json") for c in load_json(p)["companies"]))
        self.assertEqual(payload["execution_years"][-4:], [2025, 2024, 2023, 2022])
        self.assertEqual(payload["cap_tiers"], ["大盘", "中盘", "小盘"])
        self.assertEqual(payload["markets"][0], {
            "id": "A股", "label": "A股", "status": "active",
            "company_count": len(cfg.companies), "industries": sorted({c.industry for c in cfg.companies}),
        })
        self.assertEqual(payload["markets"][1:], [
            {"id": name, "label": name, "status": "planned", "company_count": 0, "industries": []}
            for name in ("港股", "美股", "日股")
        ])
        self.assertEqual(payload, assemble_site_data())
        for comp in payload["companies"]:
            self.assertGreaterEqual(len(comp["ledgers"]), 4)
            self.assertGreaterEqual(len(comp["plans_by_year"]), 5)

    def test_full_pdf_verify_passes(self) -> None:
        exit_code = run_verify(skip_pdf_check=False)
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
