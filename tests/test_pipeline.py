"""饼多多数据管道、Schema 约束与构建产物自动化测试。"""

from __future__ import annotations

import copy
import unittest

from jsonschema import ValidationError

from bingduoduo.build import assemble_site_data, compute_ledger_stats, annual_summary
from bingduoduo.evaluation import evaluate, validate_items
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
    STATUS_DEFINITIONS,
    validate_companies_config,
    validate_ledger_file,
    validate_plan_file,
)
from bingduoduo.verify import run_verify

BASELINE = {"000002", "600048", "001979", "601155", "002244"}


class SchemaAndDataTests(unittest.TestCase):
    def test_status_display_and_rules(self) -> None:
        from unittest.mock import patch
        from bingduoduo.extract import LEDGER, status_rules

        rules = status_rules()
        self.assertTrue(LEDGER.endswith(rules))
        with patch.dict(STATUS_DEFINITIONS[0], label="新标签", description="新说明"):
            self.assertEqual(status_rules(), rules)
        with patch.dict(STATUS_DEFINITIONS[0], extraction_rule="新规则"):
            self.assertNotEqual(status_rules(), rules)
        exported = assemble_site_data()["status_definitions"]
        self.assertEqual([s["key"] for s in exported],
                         ["达标", "部分兑现", "未达标", "方向性", "待核实", "未到期"])
        self.assertEqual(exported[3]["label"], "方向性计划")
        for status in exported:
            self.assertEqual(set(status), {"key", "label", "group", "short_desc", "description"})
            self.assertTrue(all(status.values()))

    def test_companies_config_is_valid(self) -> None:
        raw = load_json(CONFIG_PATH)
        validate_companies_config(raw)
        self.assertEqual(len(raw["companies"]), 300)
        self.assertTrue(BASELINE <= {c["code"] for c in raw["companies"]})

    def test_market(self) -> None:
        raw = load_json(CONFIG_PATH)
        company = raw["companies"][0]
        for key, values in (
            ("market", ["A股", "港股", "美股", "日股", "欧股"]),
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

    def test_four_years_v2(self) -> None:
        data = assemble_site_data()
        self.assertTrue({"2022", "2023", "2024", "2025"} <= data["annual_summary"].keys())
        for year, expected in {
            "2022": (2029, 106, 203, 253),
            "2023": (2035, 127, 205, 247),
            "2024": (2044, 79, 162, 214),
            "2025": (2019, 94, 150, 203),
        }.items():
            row = data["annual_summary"][year]
            self.assertEqual((row["total_plan_count"], row["H"], row["D"], row["Q"]), expected)
        for c in data["companies"]:
            for entry in c["ledgers"]:
                stats = entry["stats"]
                self.assertNotIn("delivery_rate", stats)
                self.assertNotIn("quantified_rate", stats)
                self.assertEqual(entry["schema_version"], "2.0")
                self.assertEqual(stats["ranking_eligible"], stats["D"] >= 2)
                self.assertEqual(stats["hit_rate"], stats["H"] / stats["D"] if stats["D"] else None)
                for item in entry["items"]:
                    rule = item["evaluation"]
                    if rule and rule["kind"] != "group":
                        self.assertNotEqual(item["status"], "部分兑现")
                        self.assertEqual(rule["is_expired"], item["status"] != "未到期")

    def test_project_breakdown_counts_only_totals(self) -> None:
        for year in (2022, 2023, 2024):
            ledger = load_json(CURATED_LEDGERS_DIR / f"{year}.json")
            rows = next(c["items"] for c in ledger["companies"] if c["code"] == "601155")
            children = [x for x in rows if not x["counts_in_summary"]]
            self.assertEqual(len(children), 4)
            for child in children:
                parent = next(x for x in rows if x["id"] == child["parent_id"])
                self.assertTrue(parent["counts_in_summary"])
                self.assertEqual(parent["plan_quote"], child["plan_quote"])
                self.assertEqual("竣工" in parent["metric"], "竣工" in child["metric"])
                self.assertTrue(child["result_quote"].startswith("合计"))
            stats = compute_ledger_stats(rows, "2.0")
            self.assertEqual((stats["Q"], stats["D"], stats["H"]), (6, 5, 0 if year == 2022 else 3))
            children[0]["page_sums"][0] += 1
            with self.assertRaises(ValueError):
                validate_items(rows)
            children[0]["page_sums"][0] -= 1
            children[0].update(parent_id=None, counts_in_summary=True)
            with self.assertRaises(ValueError):
                validate_items(rows)

    def test_cross_year_due_once(self) -> None:
        company = next(c for c in assemble_site_data()["companies"] if c["code"] == "000002")
        by_year = {e["execution_year"]: e for e in company["ledgers"]}
        origin, due = by_year[2024], by_year[2025]
        item = next(x for x in origin["items"] if x.get("due_year") == 2025)
        self.assertFalse(item["evaluation"]["is_expired"])
        self.assertIsNone(item["evaluation"]["actual_value"])
        self.assertEqual(origin["stats"]["Q"], 3)
        self.assertEqual([m["id"] for m in due["maturities"]], [item["id"]])
        self.assertEqual(due["maturities"][0]["status"], "未达标")
        self.assertEqual((due["stats"]["D"], due["stats"]["numeric_plan_count"]), (3, 2))
        raw = load_json(CURATED_LEDGERS_DIR / "2024.json")
        debt = next(x for c in raw["companies"] for x in c["items"] if "maturity" in x)
        debt["maturity"]["actual_value"] = 384.3
        with self.assertRaises(ValueError):
            validate_ledger_file(raw)

    def test_partial_table_is_not_full_year(self) -> None:
        ledger = load_json(CURATED_LEDGERS_DIR / "2023.json")
        rows = next(c["items"] for c in ledger["companies"] if c["code"] == "001979")
        for x in rows[1:3]:
            self.assertEqual(x["status"], "待核实")
            self.assertIsNone(x["evaluation"]["actual_value"])
            x["evaluation"]["actual_value"] = x["reference_area"]
            with self.assertRaises(ValueError):
                evaluate(x)

    def test_products_and_financing_units(self) -> None:
        ledger = load_json(CURATED_LEDGERS_DIR / "2022.json")
        rows = next(c["items"] for c in ledger["companies"] if c["code"] == "601012")
        self.assertEqual([x["status"] for x in rows], ["部分兑现", "未达标", "达标"])
        self.assertEqual([p["status"] for p in evaluate(rows[0])["parts"]], ["未达标", "未达标", "达标"])
        self.assertEqual(compute_ledger_stats(rows, "2.0")["hit_rate"], 2/6)
        rows[0]["evaluation"]["parts"][0]["actual_value"] = 85
        with self.assertRaises(ValueError):
            validate_items(rows)
        ledger = load_json(CURATED_LEDGERS_DIR / "2023.json")
        cost = next(c["items"] for c in ledger["companies"] if c["code"] == "002244")[7]
        self.assertEqual(cost["evaluation"]["unit"], "%")
        self.assertIn("0.4 个百分点", cost["result_quote"])
        cost["evaluation"]["actual_value"] = 0.4
        with self.assertRaises(ValueError):
            validate_items([cost])

    def test_numeric_rules_and_classification(self) -> None:
        data = assemble_site_data()
        entries = {c["code"]: next((ledger for ledger in c["ledgers"] if ledger["execution_year"] == 2025), None)
                   for c in data["companies"]}
        entries = {code: entry for code, entry in entries.items() if entry is not None}
        self.assertNotIn("600941", entries)
        self.assertEqual(len(entries), 296)
        self.assertEqual(sum(len(entry["items"]) for entry in entries.values()), 2019)
        vanke = entries["000002"]
        self.assertEqual(vanke["stats"]["numeric_plan_rate"], 2/15)
        self.assertEqual([f"{x['progress']['ratio']:.1%}" for x in vanke["items"][:2]],
                         ["88.5%", "91.3%"])
        self.assertEqual(vanke["stats"]["hit_rate"], 0)
        liquor = entries["600519"]["items"]
        self.assertEqual(liquor[5]["target_type"], "方向表述")
        self.assertEqual(liquor[0]["progress"]["detail"], "低于中心值约 10.2 个百分点")
        self.assertEqual(entries["603369"]["items"][0]["progress"]["detail"], "低于下沿 16.81 个百分点")
        fraction = entries["601012"]["items"][3]
        self.assertEqual(fraction["evaluation"]["target_value"], 25)
        self.assertEqual(fraction["status"], "待核实")
        self.assertEqual(entries["601012"]["stats"]["coverage_rate"], 0.5)
        self.assertFalse(entries["002273"]["stats"]["ranking_eligible"])
        self.assertTrue(vanke["stats"]["ranking_eligible"])
        self.assertAlmostEqual(data["annual_summary"]["2025"]["equal_weight_rate"], 613/1080)
        self.assertAlmostEqual(data["annual_summary"]["2025"]["hit_rate"], 94/150)

    def test_v2_rejects_false_status_values_and_evidence(self) -> None:
        raw = load_json(CURATED_LEDGERS_DIR / "2025.json")
        for code, idx, key, value in [
            ("000002", 0, "actual_value", 591.71), ("000002", 0, "target_value", 1),
            ("000002", 0, "unit", "平方米"), ("600519", 0, "actual_value", -1.19),
            ("601155", 5, "actual_value", 78.15), ("601012", 3, "actual_value", 22.87),
        ]:
            ledger = copy.deepcopy(raw)
            x = next(c for c in ledger["companies"] if c["code"] == code)["items"][idx]
            x["evaluation"][key] = value
            with self.subTest(code=code, key=key), self.assertRaises(ValueError):
                validate_ledger_file(ledger)
        item = next(c for c in raw["companies"] if c["code"] == "000002")["items"][0]
        for status in ("部分兑现", "达标", "待核实"):
            with self.assertRaises(ValueError):
                validate_items([dict(item, status=status)])

    def test_v2_deduplication_and_boundary(self) -> None:
        data = load_json(CURATED_LEDGERS_DIR / "2025.json")
        root = next(c for c in data["companies"] if c["code"] == "000002")["items"][0]
        child = dict(root, id="明细", counts_in_summary=False, parent_id=root["id"])
        validate_items([root, child])
        s = compute_ledger_stats([root, child], "2.0")
        self.assertEqual((s["Q"], s["D"], s["numeric_plan_count"]), (1, 1, 2))
        with self.assertRaises(ValueError):
            validate_items([root, dict(child, counts_in_summary=True)])
        with self.assertRaises(ValueError):
            validate_items([root, dict(child, parent_id="其他公司")])
        future = dict(root, evaluation=dict(root["evaluation"], is_expired=False, actual_value=None),
                      status="未到期")
        validate_items([future])
        self.assertIsNone(compute_ledger_stats([future], "2.0")["hit_rate"])
        self.assertIsNone(annual_summary([compute_ledger_stats([future], "2.0")])["equal_weight_rate"])
        for op, expected in ((">", "未达标"), (">=", "达标")):
            e = dict(root["evaluation"], operator=op, actual_value=668.8)
            self.assertEqual(evaluate(dict(root, evaluation=e, result_quote=root["plan_quote"], actual=root["target"]))["status"], expected)

    def test_double_digit_growth_is_metric_specific(self) -> None:
        ledger = load_json(CURATED_LEDGERS_DIR / "2023.json")
        item = next(c["items"][0] for c in ledger["companies"] if c["code"] == "000858")
        self.assertEqual(evaluate(item)["status"], "达标")
        for field, value in (("target_value", 9), ("operator", ">"), ("unit", "亿元")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_items([dict(item, evaluation=dict(item["evaluation"], **{field: value}))])
        for field, value in (("metric", "营业收入增速"), ("target", "营业总收入保持增长"),
                             ("plan_quote", "营业总收入未能保持两位数增长。")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_items([dict(item, **{field: value})])
        # 同一句中的归母净利润增速不能替代收入增速。
        with self.assertRaisesRegex(ValueError, "同口径收入"):
            evaluate(dict(item, actual="同比增长13.19%",
                          evaluation=dict(item["evaluation"], actual_value=13.19)))

    def test_financial_table_columns_and_precision(self) -> None:
        ledger = load_json(CURATED_LEDGERS_DIR / "2023.json")
        rows = {c["code"]: c["items"] for c in ledger["companies"]}
        profit, growth = rows["600887"][1], rows["600570"][0]
        self.assertEqual(profit["evaluation"]["actual_value"], 117.2118778665)
        self.assertEqual(growth["evaluation"]["actual_value"], 11.98)
        for item, wrong in ((profit, 117.21), (profit, 106.3019031967), (growth, 6.49), (growth, 74.85)):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "表格折算错误"):
                evaluate(dict(item, actual=f"{wrong}{item['evaluation']['unit']}",
                              evaluation=dict(item["evaluation"], actual_value=wrong)))
        for item, label, other in ((profit, "合并利润表", "母公司利润表"),
                                   (profit, "元", "万元"), (profit, "2023", "2022"),
                                   (growth, "营业收入", "营业成本")):
            header = item["table_header"]
            with self.subTest(label=label), self.assertRaises(ValueError):
                evaluate(dict(item, table_header=dict(header, quote=header["quote"].replace(label, other))))

    def test_bounds_and_project_name(self) -> None:
        raw = load_json(CURATED_LEDGERS_DIR / "2025.json")
        companies = {c["code"]: c["items"] for c in raw["companies"]}
        project = companies["600519"][5]
        with self.assertRaises(ValueError):
            validate_items([dict(project, target_type="数值", status="待核实")])
        shipment = companies["601012"][2]
        rule = dict(shipment["evaluation"], actual_value=111.56)
        sample = dict(shipment, actual="111.56 GW", result_quote="111.56 GW", evaluation=rule)
        self.assertEqual(evaluate(sample)["status"], "达标")
        rule["operator"] = "between"
        self.assertEqual(evaluate(sample)["status"], "未达标")
        self.assertEqual(evaluate(sample)["detail"], "高于上沿 21.56 GW")
        self.assertIsNone(evaluate(companies["002244"][1])["ratio"])
        self.assertIsNone(evaluate(companies["002244"][6])["ratio"])
        self.assertGreater(evaluate(companies["601155"][2])["ratio"], 1)

    def test_all_plan_files_are_valid(self) -> None:
        plan_files = sorted(CURATED_PLANS_DIR.glob("*.json"))
        self.assertEqual(len(plan_files), 300)
        self.assertEqual({p.stem for p in plan_files}, set(load_config().by_code()))
        total = 0
        for path in plan_files:
            data = load_json(path)
            validate_plan_file(data)
            if path.stem in BASELINE:
                total += sum(p["report_year"] <= 2025 for p in data["plans"])
        self.assertEqual(total, 81)

    def test_all_ledgers_are_valid(self) -> None:
        from bingduoduo.collect import TEXT_ISSUE

        ledger_files = sorted(CURATED_LEDGERS_DIR.glob("*.json"))
        self.assertEqual([p.stem for p in ledger_files[:4]], ["2022", "2023", "2024", "2025"])
        all_codes = set(load_config().by_code())
        expected = {
            2022: all_codes - {"600941", "601899", "601688", "600938", "688041", "688271", "300888", "688281"},
            2023: all_codes - {"601899", "601688"},
            2024: all_codes - {"601688", "002920"},
            2025: all_codes - {"600941", "601688", "000998", "002920"},
        }
        coverage = {(r["code"], r["year"]): r for r in load_manifest()["coverage"]}
        self.assertEqual(len(coverage), 1500)
        self.assertEqual(coverage[("688281", 2021)]["status"], "尚未上市")
        self.assertEqual(coverage[("688281", 2022)]["status"], "无可核对计划")
        self.assertEqual(coverage[("688281", 2022)]["reason"], "无上一年度报告可供跨年对照")
        for year in (2023, 2024, 2025):
            self.assertTrue(coverage[("002920", year)]["plan_reason"].strip())
        for year in (2024, 2025):
            self.assertEqual(coverage[("002920", year)]["status"], "无可核对计划")
            self.assertEqual(coverage[("002920", year)]["reason"], "上年无可核对计划")
        self.assertTrue(coverage[("300888", 2021)]["plan_reason"].strip())
        self.assertEqual(coverage[("300888", 2022)]["reason"], "上年无可核对计划")
        self.assertTrue(coverage[("000657", 2025)]["plan_reason"].strip())
        self.assertEqual(coverage[("000998", 2025)]["plan_reason"], TEXT_ISSUE)
        for year in range(2021, 2025):
            self.assertTrue(coverage[("601688", year)]["plan_reason"].strip())
            self.assertEqual(coverage[("601688", year + 1)]["reason"], "上年无可核对计划")
        self.assertEqual(coverage[("601899", 2022)]["plan_reason"], TEXT_ISSUE)
        for year in (2022, 2023):
            self.assertEqual(coverage[("601899", year)]["status"], "无可核对计划")
            self.assertEqual(coverage[("601899", year)]["reason"], f"2022 {TEXT_ISSUE}")
        self.assertEqual(coverage[("600941", 2021)]["status"], "尚未上市")
        self.assertEqual(coverage[("600941", 2022)]["status"], "无可核对计划")
        self.assertEqual(coverage[("600941", 2022)]["reason"], "无上一年度报告可供跨年对照")
        self.assertEqual(coverage[("600941", 2025)]["status"], "无可核对计划")
        self.assertEqual(coverage[("600941", 2025)]["reason"], "上年无可核对计划")
        total = 0
        for path in ledger_files:
            ledger = load_json(path)
            validate_ledger_file(ledger)
            if ledger["execution_year"] <= 2025:
                self.assertEqual({c["code"] for c in ledger["companies"]}, expected[ledger["execution_year"]])
                total += sum(len(c["items"]) for c in ledger["companies"] if c["code"] in BASELINE)
        self.assertEqual(total, 180)

    def test_ledger_rejects_unknown_status(self) -> None:
        ledger = copy.deepcopy(load_json(CURATED_LEDGERS_DIR / "2024.json"))
        ledger["companies"][0]["items"][0]["status"] = "随便编的状态"
        with self.assertRaises(ValidationError):
            validate_ledger_file(ledger)

    def test_ledger_requires_result_evidence_for_resolved_status(self) -> None:
        ledger = copy.deepcopy(load_json(CURATED_LEDGERS_DIR / "2024.json"))
        item = next(c for c in ledger["companies"] if c["code"] == "000002")["items"][0]
        item["status"] = "未达标"
        item["result_page"] = None
        item["result_quote"] = None
        with self.assertRaises(ValueError):
            validate_ledger_file(ledger)

    def test_ledger_rejects_half_result_evidence(self) -> None:
        ledger = copy.deepcopy(load_json(CURATED_LEDGERS_DIR / "2024.json"))
        item = next(c for c in ledger["companies"] if c["code"] == "000002")["items"][0]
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
        self.assertEqual(payload["summary"]["company_count"], 300)
        self.assertEqual(payload["summary"]["report_count"], 1529)
        self.assertEqual(payload["summary"]["plan_count"], 10104)
        self.assertEqual(payload["summary"]["ledger_item_count"], 8127)
        self.assertEqual(payload["summary"]["plan_count"], sum(
            len(load_json(p)["plans"]) for p in CURATED_PLANS_DIR.glob("*.json")))
        self.assertEqual(payload["summary"]["ledger_item_count"], sum(
            len(c["items"]) for p in CURATED_LEDGERS_DIR.glob("*.json") for c in load_json(p)["companies"]))
        self.assertEqual(payload["execution_years"][-4:], [2025, 2024, 2023, 2022])
        self.assertEqual(payload["tiers"], ["沪深300", "中证500", "中证1000", "其他"])
        self.assertEqual(payload["markets"][0], {
            "id": "A股", "label": "A股", "status": "active",
            "company_count": len(cfg.companies), "industries": sorted({c["industry_name"] for c in payload["companies"]}),
        })
        self.assertEqual(payload["markets"][1:], [
            {"id": name, "label": name, "status": "planned", "company_count": 0, "industries": []}
            for name in ("港股", "美股", "日股")
        ])
        self.assertEqual(payload, assemble_site_data())
        for comp in payload["companies"]:
            if comp["code"] == "600941":
                self.assertEqual([e["execution_year"] for e in comp["ledgers"]], [2024, 2023])
                self.assertEqual(sorted(p["report_year"] for p in comp["plans_by_year"]), [2022, 2023, 2025])
                self.assertEqual(len(comp["reports"]), 4)
            elif comp["code"] == "601688":
                self.assertEqual(comp["ledgers"], [])
                self.assertEqual([p["report_year"] for p in comp["plans_by_year"]], [2025])
            elif comp["code"] in {"600938", "688041", "688271", "300888", "688281"}:
                self.assertEqual([e["execution_year"] for e in comp["ledgers"]], [2025, 2024, 2023])
                self.assertEqual(sorted(p["report_year"] for p in comp["plans_by_year"]), [2022, 2023, 2024, 2025])
            elif comp["code"] == "002920":
                self.assertEqual([e["execution_year"] for e in comp["ledgers"]], [2023, 2022])
                self.assertEqual(sorted(p["report_year"] for p in comp["plans_by_year"]), [2021, 2022])
            elif comp["code"] == "000998":
                self.assertEqual([e["execution_year"] for e in comp["ledgers"]], [2024, 2023, 2022])
                self.assertEqual(sorted(p["report_year"] for p in comp["plans_by_year"]), [2021, 2022, 2023, 2024])
                self.assertEqual([(r["year"], r["announcement_id"]) for r in comp["reports"]
                                  if r.get("text_issue")], [(2025, "1225122138")])
            elif comp["code"] == "601899":
                self.assertEqual([e["execution_year"] for e in comp["ledgers"]], [2025, 2024])
                self.assertEqual(sorted(p["report_year"] for p in comp["plans_by_year"]),
                                 [2021, 2023, 2024, 2025])
                self.assertEqual([(r["year"], r["announcement_id"]) for r in comp["reports"]
                                  if r.get("text_issue")], [(2022, "1225550230")])
            elif comp["code"] == "000657":
                self.assertEqual([e["execution_year"] for e in comp["ledgers"]], [2025, 2024, 2023, 2022])
                self.assertEqual(sorted(p["report_year"] for p in comp["plans_by_year"]), [2021, 2022, 2023, 2024])
            else:
                self.assertGreaterEqual(len(comp["ledgers"]), 4)
                self.assertGreaterEqual(len(comp["plans_by_year"]), 5)

    def test_full_pdf_verify_passes(self) -> None:
        exit_code = run_verify(skip_pdf_check=False)
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
