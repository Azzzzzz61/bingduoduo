"""核心优先路由的黄金样本取自审计基线，独立于后续账本清洗。"""
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from bingduoduo import extract
from bingduoduo.classifications import digest
from bingduoduo.config import CURATED_PLANS_DIR, load_json
from bingduoduo.evaluation import has_quantity, validate_items
from bingduoduo.schemas import routed_type


def route(quote: str) -> str | None:
    return routed_type(dict(source_quote=quote, target_type="方向表述"))


class PrecisionTests(unittest.TestCase):
    def test_false_positives(self) -> None:
        cases = {
            "型号与品牌": ("400G", "50G PON", "6E2I", "Hi4", "Hi4-T", "Hi4-Z",
                        "国窖1573", "5G-A", "TOPCon", "DDR5", "C919", "1.6T"),
            "枚举口号": ("四个一流", "做到四个坚定不移", "三个领域", "六个结合", "两个增值",
                        "实现四个一流", "完成三项重点工作"),
            "虚数与定语": ("千人千面", "过亿大单品群", "百万千瓦商用快堆", "打造百万终端", "千家万户"),
            "项目规格": ("25万吨/年热塑性弹性体项目", "1GW TOPCon中试线", "新建1GW TOPCon中试线",
                       "新建25万吨/年热塑性弹性体项目", "提升千万千瓦级项目的建设管理经验"),
        }
        for group, texts in cases.items():
            for text in texts:
                with self.subTest(group=group, text=text):
                    self.assertFalse(has_quantity(text))
                    self.assertEqual(route(text), "方向表述")

    def test_ten_audited_quotes(self) -> None:
        # 按报告年与原句片段定位，不依赖计划序号和清洗后的分型。
        samples = {
            "600019": ("1,620", "2618万吨", "3000万吨", "3259万吨", "3486万吨"),
            "600585": ("3.25亿吨", "3.07亿吨", "2.99亿吨", "2.68亿吨", "2.60亿吨"),
        }
        for code, markers in samples.items():
            plans = load_json(CURATED_PLANS_DIR / f"{code}.json")["plans"]
            for year, marker in enumerate(markers, 2021):
                with self.subTest(code=code, year=year):
                    quotes = {p["source_quote"] for p in plans if p["report_year"] == year
                              and marker in "".join(p["source_quote"].split())}
                    self.assertTrue(quotes)
                    for quote in quotes:
                        self.assertTrue(has_quantity(quote))
                        self.assertEqual(route(quote), "数值")

    def test_independent_signals(self) -> None:
        for text in ("市场占有率50%以上", "人均钢产量达到1,620 吨/人·年", "产品销量2618万吨",
                     "成本环比削减30亿元", "出货量10～12GW", "新增一百家门店", "行业前十",
                     "净销量（不含贸易量）2.99亿吨", "Hi4-T销量达到20万辆", "营业收入不低于20%的增长"):
            with self.subTest(text=text):
                self.assertEqual(route(text), "数值")

    def test_event_boundaries(self) -> None:
        for text in ("坚持交付为王", "提升交付时效", "保障产品品质与交付", "加快项目验收流程",
                     "为营收增长注入新动力", "打造收入增长的核心引擎", "做好新建项目开工准备",
                     "已投产项目要早日达标", "制定扭亏计划", "持续改善投产效益"):
            with self.subTest(text=text):
                self.assertEqual(route(text), "方向表述")
        for text in ("甲项目建成投产", "按期交付", "完成首批设备交付", "甲工程通过验收",
                     "完成甲公司收购", "新药获批", "上线甲系统", "推动产品销售收入稳健增长。",
                     "实现扭亏为盈", "启动建设", "新建区域销售中心"):
            with self.subTest(text=text):
                self.assertEqual(route(text), "可验事项")

    def test_ledger_and_route_are_independent(self) -> None:
        self.assertIsNone(routed_type({"source_quote": "净利润增长10%"}))
        for kind in ("数值", "可验事项"):
            self.assertEqual(routed_type(dict(source_quote="继续优化服务", target_type=kind)), kind)
        item = dict(id="甲", counts_in_summary=True, parent_id=None, target_type="数值",
                    status="待核实", evaluation=None, plan_quote="甲产品 万吨 10～12")
        validate_items([item])
        for text in ("只有方向", "2025年", "推进5G技术"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "数值计划必须有原文依据"):
                validate_items([dict(item, plan_quote=text)])

    def test_income_context(self) -> None:
        before = dict(code="000001", year=2024, announcement_id="1")
        after = dict(code="000001", year=2025, announcement_id="2")
        with TemporaryDirectory() as tmp, patch.object(extract, "build_plan_context", return_value=""), \
                patch.object(extract, "build_result_context", return_value="") as context:
            engine = Mock(ledgers=Path(tmp), years=set(), force=True, core_only_ledger=True, reasons={})
            for keyword in ("营收", "总营收", "营业收入", "营业总收入", "总营业收入",
                            "净利润", "保险服务收入", "利息净收入", "销量"):
                with self.subTest(keyword=keyword):
                    plans = [dict(report_id="1", planning_year=2025, target_type="数值",
                                  source_quote=keyword + "增长10%")]
                    extract.extract_ledger_for_company_year(engine, before, after, plans)
                    context.assert_called_once_with(after, include_income=keyword != "销量")
                    context.reset_mock()

    def test_digest_formats(self) -> None:
        value = [{"年度": 2025, "id": "甲"}, None]
        self.assertEqual(extract._digest(value), "768f84d03a43b00f87adb4d37bf9370859989523084d9e4e7155e1043f7d8b22")
        self.assertEqual(digest(value), "e109380e05581d239fb1b4fb4c1edf6330cda099501486ea06c8c6c7eae3a1c9")
