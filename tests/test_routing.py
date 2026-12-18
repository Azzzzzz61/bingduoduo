"""核心优先的数值词法、状态和证据边界。"""

from __future__ import annotations

import unittest

from bingduoduo.evaluation import evaluate, has_quantity, validate_items
from bingduoduo.schemas import routed_type


class RoutingTests(unittest.TestCase):
    def test_noise(self) -> None:
        for text in (
            "（1）拓展5G、6G、Wi-Fi 7、3D与GPT-4技术",
            "1、推进平台2.0和产品3.0，升级V3.5、V4.0",
            "以1+2+N和1+N为战略布局",
            "十四五和十五五期间实行一企一策，推进一体化，打造新一轮一流品牌",
            "二零二五年把握快速增长机遇，成为业绩增长的新引擎",
            "实现稳健增长，结合增长导向，拓展增长空间，注重有质量增长，保持增长态势",
            "围绕交付能力展开工作，构建成熟体系",
            "提升项目验收效率，优化上线流程，把握新建数据中心机遇",
            "新业务成为公司收入增长的新引擎",
            "在初步构建了全国1,400多家门店网络的基础上，升级运营模式",
            "推动0.06mm超薄铝箔的市场拓展，发展50G PON技术",
            "以甲乙20白酒为发展基准线，提升甲乙30、甲乙40产品的档次",
        ):
            with self.subTest(text=text):
                self.assertFalse(has_quantity(text))
                self.assertEqual(routed_type(dict(source_quote=text, target_type="方向表述")), "方向表述")

    def test_hard_signals(self) -> None:
        for text in ("5G业务营业收入增长10%", "原油产量898.6百万桶", "研发投入不低于5%",
                     "双位数增长", "新增五家门店", "（2）装机5GW", "平台2.0新增3家客户",
                     "投产3.0万吨", "增幅为2.0%", "十四五末营业目标超500亿",
                     "在构建了全国100多家门店网络的基础上，再增十家门店", "产品厚度降至0.06mm"):
            with self.subTest(text=text):
                self.assertEqual(routed_type(dict(source_quote=text, target_type="方向表述")), "数值")
        for text in ("甲项目投产", "甲项目竣工", "完成甲公司收购", "上线甲系统", "甲产品获批",
                     "营业收入增长", "利润实现正增长", "收入增速高于行业平均值",
                     "使得门店数量有较大的增长", "实现销售和市场份额快速增长"):
            with self.subTest(text=text):
                self.assertEqual(routed_type(dict(source_quote=text, target_type="方向表述")), "可验事项")

    def test_currency(self) -> None:
        item = dict(metric="营业目标", plan_quote="规划了超500 亿的营业目标", target="超500亿的营业目标",
                    evaluation=dict(kind="scale", operator=">", unit="亿元", target_value=500,
                                    actual_value=None, is_expired=False, is_approx=False))
        self.assertEqual(evaluate(item)["status"], "未到期")
        for bad in (dict(metric="产量"), dict(plan_quote="产量超500亿件"), dict(plan_quote="超500亿美元"),
                    dict(evaluation=dict(item["evaluation"], operator=">=")),
                    dict(evaluation=dict(item["evaluation"], target_value=50))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evaluate({**item, **bad})

    def test_partial_requires_both_quotes(self) -> None:
        item = dict(id="甲", metric="项目", target_type="可验事项", status="部分兑现",
                    counts_in_summary=True, parent_id=None, plan_quote="甲乙两项目投产",
                    result_quote="甲项目已投产", evaluation=None,
                    partial_evidence=dict(completed="甲项目已投产", quote="乙项目仍在建设", missed="乙项目未投产"))
        with self.assertRaisesRegex(ValueError, "须分别引用"):
            validate_items([item])

    def test_production_units_and_year(self) -> None:
        item = dict(id="000001-2025-01", metric="甲产品", target="产量10～12万吨",
                    plan_quote="甲产品 万吨 10～12", actual="产量10.1234万吨",
                    result_page=4, result_quote="甲产品 吨 101,234 80,000 26.54%",
                    table_header=dict(page=4, quote="主要产品 单位 2025年全年产量 2024年全年产量 同比变动"),
                    evaluation=dict(kind="range", operator=">=", unit="万吨", target_min=10, target_max=12,
                                    actual_value=10.1234, is_expired=True, is_approx=False))
        self.assertEqual(evaluate(item)["status"], "达标")
        header = item["table_header"]["quote"]
        for change in (dict(result_page=5), dict(table_header=dict(page=4, quote=header.replace("2024", "2023"))),
                       dict(result_quote="甲产品 吨 80,000 101,234 26.54%"),
                       dict(plan_quote="乙产品 万吨 10～12"), dict(plan_quote="甲产品 吨 10～12"),
                       dict(result_quote="甲产品 万吨 101,234 80,000 26.54%"),
                       dict(evaluation=dict(item["evaluation"], target_min=12))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate({**item, **change})

    def test_expenses_include_signed_finance_charge(self) -> None:
        header = "合并利润表 2024 年1—12 月 单位：元 币种：人民币 项目 附注 2024 年度 2023 年度"
        row = "销售费用 七、63 100000000 1 管理费用 七、64 2 1 研发费用 七、65 3 1 财务费用 七、66 -5 1"
        item = dict(id="000001-2024-01", plan_quote="计划期间费用1亿元", metric="期间费用", target="期间费用1亿元",
                    actual="期间费用1亿元", result_page=4, table_header=dict(page=4, quote=header), result_quote=row,
                    evaluation=dict(kind="scale", unit="亿元", target_value=1, actual_value=1,
                                    is_expired=True, is_approx=False, operator="<="))
        self.assertEqual(evaluate(item)["status"], "达标")
        for change in (dict(result_quote=row.replace("-5", "5")), dict(result_quote=row.split("财务")[0]),
                       dict(table_header=dict(page=4, quote=header.replace("合并", "母公司"))),
                       dict(table_header=dict(page=4, quote=header.replace("2023", "2022")))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate({**item, **change})

    def test_two_period_income_growth(self) -> None:
        item = dict(metric="营业收入增长率", target="营业收入增长10%", plan_quote="计划营业收入增长10%",
                    actual="营业收入增长10%", table_header=dict(page=3, quote="科目 本期数 上年同期数 变动比例（%）"),
                    result_page=3, result_quote="营业收入 110 100 10",
                    evaluation=dict(kind="growth", operator=">=", target_value=10, actual_value=10, unit="%",
                                    is_approx=False, is_expired=True))
        self.assertEqual(evaluate(item)["status"], "达标")
        for row in ("营业收入 100 110 10", "营业总收入 110 100 10", "营业收入 110 100 8"):
            with self.assertRaises(ValueError):
                evaluate(dict(item, result_quote=row))

    def test_split_target_and_shipment_conversion(self) -> None:
        item = dict(metric="全年整车销量", plan_quote="全年整车销量", plan_page=3,
                    baseline=dict(page=4, quote="超过10万辆"), target="全年整车销量超过10万辆",
                    result_quote="全年整车销售11万辆", actual="11万辆",
                    evaluation=dict(kind="scale", operator=">", unit="万辆", target_value=10, actual_value=11,
                                    is_expired=True, is_approx=False))
        self.assertEqual(evaluate(item)["status"], "达标")
        with self.assertRaises(ValueError):
            evaluate(dict(item, plan_page=2))
        item.update(id="000001-2024-01", metric="组件出货量", plan_quote="全年组件出货量10GW",
                    target="出货量10GW", result_quote="2024年合计组件出货量为11,000MW。", actual="出货量11GW")
        del item["baseline"]
        item["evaluation"].update(unit="GW", operator=">=")
        self.assertEqual(evaluate(item)["status"], "达标")
        for text in ("2023年合计组件出货量为11,000MW。", "2024年合计组件出货量为11MW。", "2024年销量为11,000MW。"):
            with self.assertRaises(ValueError):
                evaluate(dict(item, result_quote=text))
