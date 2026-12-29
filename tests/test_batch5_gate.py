"""Batch 5 六类年报版式适配回归单测（纯合成 PDF，不依赖外部缓存）。"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz

from bingduoduo import collect, sections
from bingduoduo.config import compute_sha256, normalize_text


class Batch5FormatRegressionTests(unittest.TestCase):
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

    def _build_pdf(self, *pages: list[str | tuple[float, str]]) -> fitz.Document:
        doc = fitz.open()
        for items in pages:
            page = doc.new_page()
            for idx, item in enumerate(items):
                y, text = item if isinstance(item, tuple) else (60 + 36 * idx, item)
                page.insert_text((40, y), text, fontname="china-s")
        doc.save(self.pdf)
        doc.close()
        return fitz.open(self.pdf)

    def _chunks(self) -> list[dict]:
        return sections.extract_sections(
            dict(code="000001", announcement_id="1", sha256=compute_sha256(self.pdf))
        )["chunks"]

    def test_1_unbookmarked_toc_variants_and_split_heading(self) -> None:
        """缺陷 1：无书签目录页（目录CONTENTS / CONTENTS+目+录 / 页次表）不误触发截断，且支持拆行章名。"""
        toc_variants = [
            ["目录CONTENTS", "第一节", "释义", "第三节", "管理层讨论与分析", "第四节", "公司治理、环境和社会"],
            ["CONTENTS", "目", "录", "第三节", "管理层讨论与分析", "第四节", "公司治理"],
            ["页次", "第一节", "重要提示", "第二节", "公司简介", "第三节", "管理层讨论与分析", "第四节", "公司治理"],
        ]
        for toc_page in toc_variants:
            with self._build_pdf(
                toc_page,
                ["管理层讨论", "与分析\u200c", "六、公司关于公司未来发展的讨论与分析", "(三)经营计划", "计划营收增长10%。"],
                ["第四节", "公司治理、环境和社会", "治理正文。"],
            ) as doc:
                lines = list(sections.iter_management_lines(doc))
                self.assertEqual({n for n, _, _ in lines}, {2})
            chunks = self._chunks()
            self.assertTrue(any(c["kind"] == "plan" and "计划营收增长10%" in str(c["lines"]) for c in chunks))

    def test_2_updated_horizontal_top_navigation_bar(self) -> None:
        """缺陷 2：新版横排常驻导航（审计报告及财务报告 + 公司治理、环境与社会）自动过滤且正确在第四章截断。"""
        nav = [
            (20, "1"),
            (38, "管理层讨论与分析"),
            (38, "公司治理、环境与社会"),
            (38, "审计报告及财务报告"),
        ]
        with self._build_pdf(
            nav + [(90, "重要提示"), (130, "正文前置说明。")],
            nav + [(90, "第三章"), (120, "管理层讨论"), (150, "与分析"), (190, "3.4 关于未来发展的讨论与分析"), (230, "推进数智化转型。")],
            nav + [(90, "第四章"), (120, "公司治理、环境与社会"), (160, "治理内容。")],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {2})
        chunks = self._chunks()
        self.assertTrue(any("推进数智化转型" in str(c["lines"]) for c in chunks))
        self.assertFalse(any("治理内容" in str(c["lines"]) for c in chunks))

    def test_3_image_chapter_divider_activated_by_text_toc(self) -> None:
        """缺陷 3：无书签且 MD&A 章扉页为纯图片时，依据文字目录校准激活并精准在下一章图片扉页截断。"""
        # 场景 A：前置章为文字标题，仅第三节为纯图片扉页
        with self._build_pdf(
            ["目录", "第二节 公司简介和主要财务指标......2", "第三节 管理层讨论与分析......3", "第四节 公司治理......5"],
            ["第二节 公司简介和主要财务指标", "公司信息。"],
            [],  # 纯图片扉页
            ["十一、公司未来发展的展望", "（二）公司2024年度经营计划", "坚持高质量发展。"],
            ["第四节 公司治理", "公司治理内容。"],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {4})
        chunks = self._chunks()
        self.assertTrue(any(c["kind"] == "plan" and "坚持高质量发展" in str(c["lines"]) for c in chunks))
        self.assertFalse(any("公司治理内容" in str(c["lines"]) for c in chunks))

        # 场景 B：整本各节（第二节/第三节/第四节）均采用纯图片扉页
        with self._build_pdf(
            ["目录", "第二节 公司简介和主要财务指标......2", "第三节 管理层讨论与分析......4", "第四节 公司治理......6"],
            [],  # p2 第二节图片扉页
            ["一、公司信息", "稳健经营。"],
            [],  # p4 第三节图片扉页
            ["十一、公司未来发展的展望", "（二）公司2024年度经营计划", "强化主业增长。"],
            [],  # p6 第四节图片扉页
            ["一、公司治理的基本状况", "治理细节。"],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {5})
        chunks = self._chunks()
        self.assertTrue(any(c["kind"] == "plan" and "强化主业增长" in str(c["lines"]) for c in chunks))
        self.assertFalse(any("治理细节" in str(c["lines"]) for c in chunks))

    def test_4_image_cover_year_fallback_from_financial_summary(self) -> None:
        """缺陷 4：纯图片封面致前 6 页无年份时，补检主要会计数据表首列年份；错年份与摘要仍严格拦截。"""
        base_pages = [
            [],  # p1 图片封面
            ["目录"],
            ["第一节 重要提示", "董事会保证真实准确完整。"],
            ["备查文件目录"],
            ["第二节 公司简介", "股票简称 测试能源", "股票代码 003035"],
            ["联系方式"],
            ["六、主要会计数据和财务指标", "2025年 2024年 本年比上年增减 2023年", "营业收入 100"],
            *([["正文"]] * 4),
        ]
        row = dict(code="003035", company="测试能源", year=2025, title="测试能源2025年年度报告")
        with self._build_pdf(*base_pages) as doc:
            self.assertEqual(collect._check_identity(doc, row), len(base_pages))
        # 错年份（拿 2025 年报冒充 2024 年报）仍必须报错
        with self._build_pdf(*base_pages) as doc:
            with self.assertRaises(collect.IdentityError):
                collect._check_identity(doc, {**row, "year": 2024, "title": "测试能源2024年年度报告"})
        # 摘要仍必须报错
        summary_pages = list(base_pages)
        summary_pages[6] = ["本年度报告摘要来自年度报告全文", "主要会计数据 2025年 2024年"]
        with self._build_pdf(*summary_pages) as doc:
            with self.assertRaises(collect.IdentityError):
                collect._check_identity(doc, row)

    def test_5_combined_bank_and_repeated_company_income_statement(self) -> None:
        """缺陷 5：支持合并及银行利润表（含异体字「幵」）与同页双标题「合并及公司利润表」。"""
        # 1) 同页双标题「合并及公司利润表」不应被自身后缀「公司利润表」截断
        with self._build_pdf(
            ["中国电信股份有限公司", "2024年度合并及公司利润表", "（单位：元）", "合并及公司利润表", "一、营业收入 500 400"],
            ["合并及公司现金流量表", "现金流内容"],
        ) as doc:
            pages = sections.table_pages(doc, range(1, 3), income=True)
            self.assertEqual(list(pages), [1])
            self.assertIn("营业收入", normalize_text(pages[1]))

        # 2) 「合并及银行利润表」及旧字形「合幵及银行利润表」
        for title in ("合并及银行利润表", "合幵及银行利润表"):
            with self._build_pdf(
                [title, "2024年度", "本集团 本银行", "一、营业收入 221,236 203,137"],
                ["合并及银行现金流量表", "其他"],
            ) as doc:
                pages = sections.table_pages(doc, range(1, 3), income=True)
                self.assertEqual(list(pages), [1])
                self.assertIn("221,236", normalize_text(pages[1]))

    def test_6_nested_cn_numbered_plan_and_footer_only_tail_page(self) -> None:
        """缺陷 6：「(三)经营计划」内嵌「一、/二、/三、」子项不被误截断，且纯页眉/页码尾页被剥离。"""
        with self._build_pdf(
            [
                "第三节 管理层讨论与分析",
                "六、公司关于公司未来发展的讨论与分析",
                "(三)经营计划",
                "公司将重点做好如下工作：",
                "一、加速聚合核心生态",
                "推进主业增长。",
                "二、抢抓综合能源机遇",
                "扩大清洁能源规模。",
            ],
            [
                "三、构建智能平台",
                "完成数字化升级。",
                "(四)可能面对的风险",
                "原材料价格波动风险。",
            ],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            covered = sections.resolve_section_ranges(lines)
            plan_texts = [lines[i][1] for i, (_, kind) in covered.items() if kind == "plan"]
            self.assertIn("一、加速聚合核心生态", plan_texts)
            self.assertIn("二、抢抓综合能源机遇", plan_texts)
            self.assertIn("完成数字化升级。", plan_texts)
            self.assertNotIn("原材料价格波动风险。", plan_texts)

        # 跨页后仅留页眉/页码尾页自动剥离
        with self._build_pdf(
            ["第三节 管理层讨论与分析", "六、公司关于公司未来发展的讨论与分析", "(三)经营计划", "完成年度目标。"],
            [(28, "57"), (30, "2025年年报"), (120, "(四)可能面对的风险"), (160, "风险描述。")],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            covered = sections.resolve_section_ranges(lines)
            plan_pages = {lines[i][0] for i, (_, kind) in covered.items() if kind == "plan"}
            self.assertEqual(plan_pages, {1})


if __name__ == "__main__":
    unittest.main()
