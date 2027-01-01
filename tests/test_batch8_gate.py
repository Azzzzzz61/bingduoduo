"""Batch 8 四类年报版式与检索适配回归单测（纯合成 PDF/模拟公告，不依赖外部缓存）。"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz

from bingduoduo import collect, sections, sync
from bingduoduo.config import CompanyConfig, ProjectConfig, compute_sha256


class Batch8FormatRegressionTests(unittest.TestCase):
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

    def test_1_collect_title_pattern_variants_and_exclusions(self) -> None:
        """缺陷 1：兼容公司前缀、_全文/_挂网版与末尾8位披露日期，同时严守摘要/更正/半年报/H股/英文排重。"""
        cfg = ProjectConfig(2021, 2025, "2026-12-29", ())
        ts = 1777219200000  # 2026-04-27

        def make_item(aid: str, title: str, company: CompanyConfig) -> dict[str, object]:
            return {
                "announcementId": aid,
                "announcementTitle": title,
                "secCode": company.code,
                "orgId": company.org_id,
                "announcementTime": ts,
                "adjunctUrl": f"finalpage/2026-04-27/{aid}.pdf",
            }

        c1 = CompanyConfig("600704", "物产中大", "gssh0600704", "sse", "A股", "1996-06-06")
        c2 = CompanyConfig("688248", "南网科技", "9900048083", "sse", "A股", "2021-12-22")
        c3 = CompanyConfig("601800", "中国交建", "gshk0001800", "sse", "A股", "2012-03-09")

        with patch.object(
            collect,
            "_announcements",
            return_value=[
                make_item("1001", "600704_物产中大_2025年_年度报告20260427", c1),
                make_item("1002", "600704_物产中大_2025年_年度报告摘要20260427", c1),
                make_item("1003", "600704_物产中大_2025年半年度报告20260427", c1),
            ],
        ):
            found = collect.discover_reports(c1, cfg)
            self.assertEqual([(r["year"], r["announcement_id"]) for r in found], [(2025, "1001")])

        with patch.object(
            collect,
            "_announcements",
            return_value=[
                make_item("2001", "南网科技：公司2021年度报告", c2),
                make_item("2002", "南网科技：公司2022年年度报告", c2),
                make_item("2003", "南网科技：公司2021年年度报告摘要", c2),
                make_item("2004", "南网科技：公司2022年半年度报告", c2),
                make_item("2005", "南网科技：公司2022年年度报告更正公告", c2),
            ],
        ):
            found = collect.discover_reports(c2, cfg)
            self.assertEqual(
                sorted((r["year"], r["announcement_id"]) for r in found),
                [(2021, "2001"), (2022, "2002")],
            )

        with patch.object(
            collect,
            "_announcements",
            return_value=[
                make_item("3001", "中国交建2021年年度报告_全文", c3),
                make_item("3002", "中国交建2022年年度报告_挂网版", c3),
                make_item("3003", "中国交建2021年H股年度报告_全文", c3),
                make_item("3004", "中国交建英文2021年年度报告_全文", c3),
            ],
        ):
            found = collect.discover_reports(c3, cfg)
            self.assertEqual(
                sorted((r["year"], r["announcement_id"]) for r in found),
                [(2021, "3001"), (2022, "3002")],
            )

    def test_2_ah_composite_chapter_and_cross_chapter_outlook_fallback(self) -> None:
        """缺陷 2：兼容「董事会报告及管理层讨论与分析」复合章名与 A+H 跨章指引回退。"""
        # 场景 1：2023-2025 复合章名「第四章 董事会报告及管理层讨论与分析」+「三、公司未来发展和展望」
        with self._build_pdf(
            ["目录", "第四章 董事会报告及管理层讨论与分析", "第五章 公司治理"],
            [
                "第四章 董事会报告及管理层讨论与分析",
                "一、公司业务概要",
                "报告期内主营业务稳健增长。",
            ],
            [
                "三、公司未来发展和展望",
                "（一）主要业务板块的行业分析和企业经营战略",
                "2025年本集团将聚焦高端装备制造与清洁能源业务，全面推进有质增长和提质增效。",
                "四、核心竞争力分析",
                "集团具备全球化布局优势。",
            ],
            ["第五章 公司治理", "公司治理基本情况。"],
            toc=[
                [1, "目录", 1],
                [1, "第四章 董事会报告及管理层讨论与分析", 2],
                [1, "第五章 公司治理", 4],
            ],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({n for n, _, _ in lines}, {2, 3})
            chunks = self._chunks()
            self.assertEqual({c["source_page"] for c in chunks}, {3})
            self.assertEqual(sync._slice_warnings(chunks, lines), set())
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("聚焦高端装备制造与清洁能源业务", text)
            self.assertNotIn("全球化布局优势", text)

        # 场景 2：2021-2022 第四章有实质「三、公司未来发展和展望」，第五章「十、公司未来发展的展望」仅含跨章指引
        pages_ah = [
            ["目录", "第四章 董事会报告", "第五章 按内地证券监管规则编制的经营情况讨论与分析"],
            [
                "第四章 董事会报告",
                "三、公司未来发展和展望",
                "展望2022年，本集团坚持有质接单、有质增长、严控风险、管理提升的经营原则，扎实推进产能升级。",
                "四、核心竞争力分析",
                "集团核心竞争力持续巩固。",
            ],
            *([["第五章补充数据", "主营业务分析明细。"]] * 6),
            [
                "第五章 按内地证券监管规则编制的经营情况讨论与分析",
                "十、公司未来发展的展望",
                "本集团未来发展的展望详情请参见本报告“第四章 董事会报告”之“三、公司未来发展和展望”。",
                "十一、接待调研、沟通、采访等活动情况",
            ],
            ["第七章 监事会报告", "监事会工作情况。"],
        ]
        with self._build_pdf(
            *pages_ah,
            toc=[
                [1, "目录", 1],
                [1, "第四章 董事会报告", 2],
                [1, "第五章 按内地证券监管规则编制的经营情况讨论与分析", 9],
                [1, "第七章 监事会报告", 10],
            ],
        ) as doc:
            lines = list(sections.iter_management_lines(doc))
            chunks = self._chunks()
            self.assertEqual({c["source_page"] for c in chunks}, {2})
            self.assertEqual(sync._slice_warnings(chunks, lines), set())
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("扎实推进产能升级", text)
            self.assertNotIn("详情请参见本报告", text)

        # 场景 3：书签跳过第四章直指第五章时，因仅命中跨章指引应自动回退至第四章实质展望
        with self._build_pdf(
            *pages_ah,
            toc=[
                [1, "目录", 1],
                [1, "第五章 管理层讨论与分析", 9],
                [1, "第七章 监事会报告", 10],
            ],
        ):
            chunks = self._chunks()
            self.assertEqual({c["source_page"] for c in chunks}, {2})
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("扎实推进产能升级", text)

    def test_3_income_table_tolerates_pdf_control_characters(self) -> None:
        """缺陷 3：合并利润表及续页页眉含 \\x03 控制符时可正常识别并准确裁界。"""
        self.assertIsNotNone(sections._INCOME.search("合并利润表\x03\n2022年1-12月"))
        self.assertIsNone(sections._INCOME.search("合并利润表附注\n说明"))

        class _FakePage:
            def __init__(self, text: str) -> None:
                self._text = text

            def get_text(self) -> str:
                return self._text

        fake_doc = [
            _FakePage("封面"),
            _FakePage("合并资产负债表\n资产总计 100"),
            _FakePage(
                "二零二二年报093\n\x03\n负债合计 50\n"
                "合并利润表\x03\n2022 年1—12 月\n单位:元  币种:人民币\n"
                "一、营业总收入 3,278,198,263.80\n"
            ),
            _FakePage("二零二二年报094\n\x03\n五、净利润 683,661,122.68\n"),
            _FakePage("二零二二年报095\n\x03\n母公司利润表\x03\n一、营业收入 100.00\n"),
        ]
        found = sections.table_pages(fake_doc, range(1, len(fake_doc) + 1), income=True)  # type: ignore[arg-type]
        self.assertEqual(sorted(found), [3, 4])
        joined = "".join(found.values())
        self.assertIn("3,278,198,263.80", joined)
        self.assertIn("683,661,122.68", joined)
        self.assertNotIn("母公司利润表", joined)

    def test_4_section_mini_toc_divider_filtered_without_hurting_body(self) -> None:
        """缺陷 4：过滤行首带2–3位页码的章节小目录扉页，消除页码跳变且不误伤正文编号列表。"""
        pages = [
            ["目录", "第三节 管理层讨论与分析"],
            ["管理层", "讨论与分析", "03"],
            [
                "ANNUAL REPORT 2021",
                "16   经营情况讨论与分析",
                "21   报告期内公司所处行业情况",
                "25   报告期内公司从事的业务情况",
                "30   报告期内核心竞争力分析",
                "33   报告期内主要经营情况",
                "46   公司关于公司未来发展的讨论与分析",
                "50   公司因不适用准则规定未披露说明",
            ],
            ["第三节", "管理层讨论与分析", "一、经营情况讨论与分析", "报告期内公司业务规模大幅增长。"],
            *([["报告期业务明细", "业务板块表现良好。"]] * 5),
            [
                "六、公司关于公司未来发展的讨论与分析",
                "（一）行业格局和趋势",
                "设备租赁行业渗透率持续提升，龙头集中度加快。",
                "（三）经营计划",
                "2022年公司计划继续扩大高空作业平台管理规模，提升数字化运营效率。",
            ],
            ["第四节 公司治理", "公司治理概况。"],
        ]
        with self._build_pdf(*pages) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertNotIn(3, {n for n, _, _ in lines})
            chunks = self._chunks()
            self.assertEqual({c["source_page"] for c in chunks}, {10})
            self.assertEqual(sync._slice_warnings(chunks, lines), set())
            text = "".join(line[0] for c in chunks for line in c["lines"])
            self.assertIn("继续扩大高空作业平台管理规模", text)

        # 反向防误伤：连续序号（10/11/12）的非小目录页面不得被过滤
        body_list_rows = [
            (8, "10 推进华东基地产能爬坡", [40.0, 60.0, 200.0, 72.0]),
            (8, "11 加快海外渠道网点布局", [40.0, 80.0, 200.0, 92.0]),
            (8, "12 完善供应链协同管理体系", [40.0, 100.0, 200.0, 112.0]),
        ]
        self.assertFalse(sections._is_section_mini_toc(body_list_rows, 8))


if __name__ == "__main__":
    unittest.main()
