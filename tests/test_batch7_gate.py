"""Batch 7 三类年报版式适配回归单测（纯合成 PDF，不依赖外部缓存）。"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz

from bingduoduo import collect, sections, sync
from bingduoduo.config import compute_sha256


class Batch7FormatRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pdf = self.root / "sample.pdf"
        for name, value in (
            ("SECTIONS_CACHE_DIR", self.root / "cache"),
            ("CURATED_PLANS_DIR", self.root / "plans"),
            ("CURATED_LEDGERS_DIR", self.root / "ledgers"),
            ("pdf_path_for", lambda _: self.pdf),
        ):
            mock = patch.object(sections, name, value)
            mock.start()
            self.addCleanup(mock.stop)

    def _build_pdf(
        self,
        *pages: list[str | tuple[float, str]],
        toc: list[list[object]] | None = None,
    ) -> fitz.Document:
        doc = fitz.open()
        for items in pages:
            page = doc.new_page()
            for idx, item in enumerate(items):
                y, text = item if isinstance(item, tuple) else (60 + 36 * idx, item)
                page.insert_text((40, y), text, fontname="china-s")
        if toc:
            doc.set_toc(toc)
        doc.save(self.pdf)
        doc.close()
        return fitz.open(self.pdf)

    def _chunks(self) -> list[dict]:
        return sections.extract_sections(
            dict(code="000001", announcement_id="1", sha256=compute_sha256(self.pdf))
        )["chunks"]

    def test_1_bank_bare_discussion_analysis_divider_nav_and_boundaries(self) -> None:
        """缺陷 A：无序号「讨论与分析」书签/章节导览扉页、顶部导航「财务报告及其他」与「财务报表分析」边界。"""
        # 场景 1：扉页为无点号小目录 + 顶部导航含「财务报告及其他」「公司治理」
        nav = [(22, "概况"), (22, "讨论与分析"), (22, "公司治理"), (22, "财务报告及其他")]
        with self._build_pdf(
            [(60, "目录"), (100, "讨论与分析"), (140, "公司治理")],
            [(220, "讨论与分析"), (310, "环境与展望"), (345, "财务报表分析"), (380, "业务综述"), (415, "更多内容请见后文")],
            [
                (70, "环境与展望"),
                (115, "展望2026年，本行坚持稳中求进工作总基调，持续优化资产负债结构。"),
                (155, "进一步提升零售与公司业务综合服务质效，守牢风险底线。"),
            ],
            nav + [(70, "财务报表分析"), (115, "报告期内本行实现营业收入稳健增长。")],
            [(216, "公司治理"), (308, "股本变动及股东情况")],
            toc=[[1, "目录", 1], [1, "讨论与分析", 2], [2, "环境与展望", 3], [1, "公司治理", 5]],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {3, 4})
            chunks = self._chunks()
            self.assertEqual({c["source_page"] for c in chunks}, {3})
            self.assertEqual(sync._slice_warnings(chunks, lines), set())
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("持续优化资产负债结构", text)
            self.assertNotIn("营业收入稳健增长", text)

        # 场景 2：扉页为带点号小目录（如 2023 版）+ 末尾「股本变动及股东情况」截断
        with self._build_pdf(
            [(60, "目录"), (100, "讨论与分析")],
            [
                (255, "讨论与分析"),
                (355, "环境与展望 . . . . . . . . . . 24"),
                (385, "财务报表分析 . . . . . . . . . 25"),
                (415, "业务综述 . . . . . . . . . . . 46"),
            ],
            [
                (75, "环境与展望"),
                (115, "展望2024年，本行将深化差异化增长极建设，保持资产质量平稳优良。"),
            ],
            nav + [(75, "财务报表分析"), (115, "利润表分析内容。")],
            [(45, "股本变动及股东情况"), (95, "普通股股份变动情况表。")],
            toc=[[1, "目录", 1], [1, "讨论与分析", 2], [2, "环境与展望", 3], [1, "股本变动及股东情况", 5]],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {3, 4})
            chunks = self._chunks()
            self.assertEqual({c["source_page"] for c in chunks}, {3})
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("深化差异化增长极建设", text)
            self.assertNotIn("普通股股份变动情况表", text)

    def test_2_chinese_numeral_annual_report_year_identity(self) -> None:
        """缺陷 B1：封面/页眉使用中文年份（如「二零二一年年度报告」）通过身份校验，错年份/摘要/扫描件仍拦截。"""
        base = [
            ["紫光股份有限公司", "二零二一年年度报告", "公告编号：2022-012"],
            ["第一节 重要提示、目录和释义"],
            ["第二节 公司简介和主要财务指标", "股票简称 紫光股份", "股票代码 000938"],
            *([["正文内容"]] * 8),
        ]
        row = dict(code="000938", company="紫光股份", year=2021, title="2021年年度报告")
        with self._build_pdf(*base) as doc:
            self.assertEqual(collect._check_identity(doc, row), len(base))

        # 兼容「〇」字形（如「二〇二三年年度报告」）
        alt = list(base)
        alt[0] = ["紫光股份有限公司", "二〇二三年年度报告"]
        with self._build_pdf(*alt) as doc:
            self.assertEqual(
                collect._check_identity(doc, {**row, "year": 2023, "title": "2023年年度报告"}),
                len(alt),
            )

        # 错年份（拿 2022 冒充 2021）必须拦截
        with self._build_pdf(*base) as doc:
            with self.assertRaises(collect.IdentityError):
                collect._check_identity(doc, {**row, "year": 2022, "title": "2022年年度报告"})

        # 中文年份摘要必须拦截
        summary = list(base)
        summary[0] = ["紫光股份有限公司", "二零二一年年度报告摘要"]
        with self._build_pdf(*summary) as doc:
            with self.assertRaises(collect.IdentityError):
                collect._check_identity(doc, row)

        # 全空白无文字层扫描件必须拦截
        with self._build_pdf(*([[]] * 12)) as doc:
            with self.assertRaises(collect.IdentityError):
                collect._check_identity(doc, row)

    def test_3_ignore_industry_and_segment_sub_outlook_before_level1_outlook(self) -> None:
        """缺陷 D：存在一级编号公司级展望主章时，忽略行业情况内二级与业务分部内四级早期展望，且不伤及既有公司。"""
        # 1) 行业情况二级「（四）未来展望」+ 业务分部四级「（6）未来发展展望」→ 均忽略，无页码跳变告警
        pages: list[list[str]] = [
            ["第三节 管理层讨论与分析", "一、报告期内公司所处行业情况", "（四） 未来展望", "第三方机构预计全球行业需求高增长。"],
            ["二、报告期内公司主营业务的经营情况", "（6）未来发展展望", "分部业务持续巩固竞争力。"],
            ["三、核心竞争力分析", "技术与渠道优势。"],
            ["四、主营业务分析", "营业收入与成本分析。"],
            ["五、资产及负债状况分析", "资产结构稳健。"],
            ["六、投资状况分析", "重大股权投资情况。"],
            [
                "十一、公司未来发展的展望",
                "（一）公司未来发展战略及业务发展规划",
                "2023年公司将持续夯实上游资源布局并推进产线达产。",
                "（二）可能面对的风险",
                "价格波动风险。",
            ],
            ["第四节 公司治理", "治理正文。"],
        ]
        with self._build_pdf(*pages) as doc:
            lines = list(sections.iter_management_lines(doc))
            chunks = self._chunks()
            warnings = sync._slice_warnings(chunks, lines)
        self.assertEqual({c["source_page"] for c in chunks}, {7})
        self.assertNotIn("切片页码跳变（相邻间隔至少5页）", warnings)
        text = "".join(line[0] for c in chunks for line in c["lines"])
        self.assertIn("持续夯实上游资源布局", text)
        self.assertNotIn("第三方机构预计", text)
        self.assertNotIn("分部业务持续巩固", text)

        # 2) 既有 200 家回归保护：「一、经营情况讨论与分析」下的「（六）未来展望」与行业章下三级「4、未来展望」仍保留
        for parent, sub in (
            ("一、经营情况讨论与分析", "（六）未来展望"),
            ("一、报告期内公司所处行业情况", "4、未来展望"),
        ):
            keep_pages = [
                ["第三节 管理层讨论与分析", parent, sub, "公司中期目标为实现300万吨增量。"],
                ["二、主营业务分析", "业务回顾。"],
                ["十一、公司未来发展的展望", "继续推进高质量发展。"],
                ["第四节 公司治理", "治理正文。"],
            ]
            with self._build_pdf(*keep_pages) as doc:
                chunks = self._chunks()
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("实现300万吨增量", text)
            self.assertIn("继续推进高质量发展", text)


if __name__ == "__main__":
    unittest.main()
