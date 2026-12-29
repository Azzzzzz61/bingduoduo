"""Batch 6 四类年报版式适配回归单测（纯合成 PDF，不依赖外部缓存）。"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz

from bingduoduo import sections, sync
from bingduoduo.config import compute_sha256


class Batch6FormatRegressionTests(unittest.TestCase):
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

    def test_1_chinese_level1_numbered_outlook_heading(self) -> None:
        """阻断 1：中文一级序号简短标题「五、展望」被识别，并在「六、...」处精准截断。"""
        self.assertEqual(sections.classify_heading("五、展望"), "outlook")
        self.assertIsNone(sections.classify_heading("（五）展望"))
        self.assertIsNone(sections.classify_heading("展望未来，公司将持续发力。"))

        with self._build_pdf(
            [
                "管理层讨论与分析",
                "四、风险管理",
                "持续健全全面风险管理体系。",
                "五、展望",
                "2026年，本集团将统筹推进业务重构与高质量发展。",
                "做好五篇大文章",
                "持续优化资产结构与资源配置。",
                "六、资本市场关注的热点问题",
                "关于零售信贷资产质量说明。",
            ],
            ["公司治理", "董事会运作情况。"],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {1})
        chunks = self._chunks()
        text = "".join(line[0] for c in chunks for line in c["lines"])
        self.assertIn("统筹推进业务重构与高质量发展", text)
        self.assertIn("持续优化资产结构与资源配置", text)
        self.assertNotIn("关于零售信贷资产质量说明", text)

    def test_2_unbookmarked_top_of_page_outlook_column_heading(self) -> None:
        """阻断 2：无 PDF 书签时页首独立栏目标题「展望」兜底识别，并在 ESG/可持续发展工作处截断。"""
        for next_section in ("可持续发展工作", "环境、社会、治理"):
            with self._build_pdf(
                [
                    (58, "经营情况讨论与分析"),
                    (90, "报告期内，本行各项业务稳健发展，主要财务指标保持良好态势。"),
                ],
                [
                    (58, "展望"),
                    (88, "2026年是十五五规划开局之年，本行计划实现人民币贷款增长8%左右。"),
                    (124, "进一步深化全球化综合化特色优势，守牢风险底线。"),
                ],
                [
                    (60, next_section),
                    (93, "本行高度重视ESG治理机制建设，积极履行社会责任。"),
                ],
                [
                    (60, "股份变动和股东情况"),
                    (93, "普通股变动情况表。"),
                ],
            ) as doc:
                self.assertEqual(doc.get_toc(), [])
                lines = list(sections.iter_management_lines(doc))
                self.assertEqual({n for n, _, _ in lines}, {1, 2})
            chunks = self._chunks()
            self.assertEqual({c["source_page"] for c in chunks}, {2})
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("人民币贷款增长8%左右", text)
            self.assertNotIn("履行社会责任", text)

    def test_3_outlook_starting_with_risk_followed_by_measures(self) -> None:
        """阻断 3：「十一、公司未来发展的展望」首行即「（一）可能面对的风险」后接「（二）对应的措施」不截断为空。"""
        with self._build_pdf(
            [
                "第三节 管理层讨论与分析",
                "十一、公司未来发展的展望",
                "（一）可能面对的风险",
                "林业政策与木材价格波动风险。",
                "（二）对应的措施",
                "1. 公司继续专注于主业，实施森林质量精准提升工程。",
                "2. 积极拓展林业技术服务与碳汇业务，增加利润增长点。",
            ],
            ["第四节 公司治理", "治理正文。"],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {1})
        chunks = self._chunks()
        text = "".join(line[0] for c in chunks for line in c["lines"])
        self.assertIn("森林质量精准提升工程", text)
        self.assertIn("拓展林业技术服务与碳汇业务", text)
        self.assertNotIn("治理正文", text)

        # 常规先讲展望/计划再列「（四）可能面对的风险」时，仍正常在风险小节处截断。
        with self._build_pdf(
            [
                "第三节 管理层讨论与分析",
                "十一、公司未来发展的展望",
                "（一）经营计划",
                "2024年计划实现稳健增长。",
                "（二）可能面对的风险",
                "宏观波动风险描述。",
            ],
        ) as doc:
            chunks = self._chunks()
        text = "".join(line[0] for c in chunks for line in c["lines"])
        self.assertIn("2024年计划实现稳健增长", text)
        self.assertNotIn("宏观波动风险描述", text)

    def test_4_ignore_early_business_line_unnumbered_year_outlook(self) -> None:
        """告警 4：存在正式编号公司级展望章节时，忽略远早于主章节的业务条线无编号「20xx年展望」。"""
        pages: list[list[str]] = [
            ["第三节 管理层讨论与分析", "二、主要业务回顾", "财富管理业务", "2026年展望", "持续做大财富管理客户规模。"],
            ["投资银行业务", "5、2026年展望", "深化重点行业投行服务。"],
            ["机构业务情况", "保持行业前列。"],
            ["资产管理业务", "稳步推进公募化转型。"],
            ["金融科技建设", "强化AI赋能。"],
            ["合规风控回顾", "风险指标持续达标。"],
            [
                "六、公司关于公司未来发展的讨论与分析",
                "(二) 公司发展战略",
                "打造科技引领的中国领先投资银行。",
                "(三) 经营计划",
                "2026年全力提升综合竞争力，实现营收利润排名稳中有进。",
                "(四) 可能面对的风险",
                "市场波动风险。",
            ],
            ["第四节 公司治理", "治理内容。"],
        ]
        with self._build_pdf(*pages) as doc:
            lines = list(sections.iter_management_lines(doc))
            chunks = self._chunks()
            warnings = sync._slice_warnings(chunks, lines)
        self.assertEqual({c["source_page"] for c in chunks}, {7})
        self.assertNotIn("切片页码跳变（相邻间隔至少5页）", warnings)
        text = "".join(line[0] for c in chunks for line in c["lines"])
        self.assertIn("实现营收利润排名稳中有进", text)
        self.assertNotIn("市场波动风险", text)


if __name__ == "__main__":
    unittest.main()
