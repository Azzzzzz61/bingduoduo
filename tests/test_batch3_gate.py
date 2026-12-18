"""年报采集和免费门禁回归。全部使用合成原件，不依赖试点缓存。"""
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz

from bingduoduo import collect, sections, sync
from bingduoduo.config import CompanyConfig, ProjectConfig, compute_sha256, normalize_text, save_json


class GateTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pdf = self.root / "1.pdf"
        for name, value in (("SECTIONS_CACHE_DIR", self.root / "cache"),
                            ("CURATED_PLANS_DIR", self.root / "plans"),
                            ("CURATED_LEDGERS_DIR", self.root / "ledgers"),
                            ("pdf_path_for", lambda _: self.pdf)):
            mock = patch.object(sections, name, value)
            mock.start()
            self.addCleanup(mock.stop)

    def document(self, *pages: list[str]) -> fitz.Document:
        doc = fitz.open()
        for texts in pages:
            page = doc.new_page()
            for i, text in enumerate(texts):
                page.insert_text((40, 60 + 40 * i), text, fontname="china-s")
        doc.save(self.pdf)
        doc.close()
        return fitz.open(self.pdf)

    def chunks(self) -> list[dict]:
        return sections.extract_sections(dict(code="000001", announcement_id="1",
                                               sha256=compute_sha256(self.pdf)))["chunks"]

    def test_issuer_suffix_and_second_search(self) -> None:
        company = CompanyConfig("000001", "测试", "org", "szse", "A股")
        cfg = ProjectConfig(2022, 2025, "2026-12-18", (company,))
        issuer = "测试海洋能源开发有限公司"
        titles = [issuer + "2022年年度报告", "测试2023年年度报告挂网版", "2024年年报报告",
                  issuer + "2025年度业绩公告（年度报告摘要）", "港股公告：2025年年报",
                  "H股2025年年报", "2025年年报摘要", "2025年年报（英文版）",
                  "独董2025年年报", "审计报告2025年年报", issuer + "2025年年报"]
        items = [dict(announcementId=str(i), announcementTitle=t, announcementTime=1740000000000,
                      secCode=company.code, orgId=company.org_id, adjunctUrl=f"finalpage/2026-03-01/{i}.pdf")
                 for i, t in enumerate(titles)]
        with patch.object(collect, "_announcements", side_effect=[items[:-1], items[-1:]]) as query:
            rows = collect.discover_reports(company, cfg)
        self.assertEqual([r["announcement_id"] for r in rows], ["0", "1", "2", "10"])
        self.assertEqual(query.call_args.args[2], "年报")

    def test_bank_chapters_and_notes(self) -> None:
        for n, outlook, strategy in [(4, "环境与展望", "战略制定及执行情况"), (5, "形势与展望", "战略执行情况")]:
            with self.document([f"{n} 讨论与分析", f"{n}.1 {outlook}", "业务目标。"],
                               [f"{n}.2 {strategy}", "战略正文。", f"{n}.3 财务报表分析", "实绩"],
                               [f"{n+1} 可持续发展信息"], ["董事会报告"]) as doc:
                lines = list(sections.iter_management_lines(doc))
                self.assertEqual(lines[-1][0], 2)
                self.assertEqual([normalize_text(lines[i][1]) for i in sections.resolve_section_ranges(lines)],
                                 [f"{n}.1{outlook}", "业务目标。", f"{n}.2{strategy}", "战略正文。"])
        with self.document(*([["财务附注"]] * 7 + [["董事会报告"], ["经营计划"], ["其他"]])) as doc:
            self.assertFalse(list(sections.iter_management_lines(doc)))

    def test_insurance_and_embedded_value(self) -> None:
        for title in ("一、市场环境与经营计划", "二、公司发展战略及经营计划"):
            with self.document(["经营业绩回顾与分析", "9 未来展望", title, "计划正文。"],
                               ["内含价值", "其他内容。"]) as doc:
                self.assertEqual(list(sections.iter_management_lines(doc))[-1][0], 1)
            self.assertEqual(self.chunks()[-1]["kind"], "plan")

    def test_broker_and_nested_outlook(self) -> None:
        for heading in ("一、经营情况的讨论与分析", "经营层讨论与分析", "（二）管理层讨论与分析"):
            with self.document([heading, "2.3 2026 年业务展望和面对的经营风险", "2.3.1 2026 年业务展望",
                                "前瞻目标。", "2.3.2 面对的经营风险", "风险正文。"],
                               ["第三章 公司治理、环境表现和社会责任"]) as doc:
                lines = list(sections.iter_management_lines(doc))
                body = [lines[i][1] for i in sections.resolve_section_ranges(lines)]
                self.assertEqual(body[-1], "前瞻目标。")
        for title in ("（五）2022年业务展望及面对的经营风险", "3.3.1 业务展望", "二零二六年展望"):
            self.assertEqual(sections.classify_heading(title), "outlook")

    def test_board_before_management_and_split_governance(self) -> None:
        for board in ("董事局报告", "董事会报告"):
            for stop in (["第四节", "公司治理、环境和社会"], ["第四节 公司治理、环境和社会"]):
                with self.document(["第二节" + board, "二、关于公司未来发展的讨论与分析",
                                    "（三）经营计划", "计划内容。"],
                                   ["第三节管理层讨论与分析", "经营回顾。"], stop + ["工作计划"]) as doc:
                    lines = list(sections.iter_management_lines(doc))
                    self.assertEqual({n for n, _, _ in lines}, {1, 2})
                self.assertEqual(self.chunks()[-1]["source_page"], 1)
        self.assertIsNone(sections.classify_heading("工作计划"))
        self.assertEqual(sections.classify_heading("二、工作计划"), "plan")

    def test_chair_target_across_lines_and_real_management(self) -> None:
        with self.document(["董事长报告", "下个年度。2026年，本集团计划产量为", "100万吨。"],
                           ["业务回顾", "回顾内容。"], ["经营情况讨论与分析", "经营实绩。"],
                           ["重要事项"]) as doc:
            self.assertEqual(list(sections.iter_management_lines(doc))[-1][0], 3)
        self.assertEqual([(c["kind"], c["source_page"]) for c in self.chunks()], [("plan", 1)])

    def test_registered_audit_requires_all_evidence(self) -> None:
        with self.document(["2025年度报告", "股票代码000001"], ["测试2025年年度报告"],
                           ["我们审计了测试股份有限公司（以下简称测试公司）财务报表",
                            "2025年12月31日的合并及母公司资产负债表"], *([["附注"]] * 7)) as doc:
            row = dict(company="测试", code="000001", year=2025, announcement_id="1")
            review = dict(**row, announcement_ids=["1"], issuer="测试股份有限公司", pages=10,
                          cover_page=1, cover="测试 2025年度报告 股票代码 000001",
                          header_page=2, statement_page=3, statement_type="审计意见")
            collect.check_review(doc, row, review)
            for change in (dict(statement_page=4), dict(issuer="其他公司"), dict(header_page=4),
                           dict(announcement_ids=["2"]), dict(pages=11)):
                with self.assertRaises(ValueError):
                    collect.check_review(doc, row, {**review, **change})

    def test_repeated_header_and_risk_boundaries(self) -> None:
        for risk in ("（四）可能面对的风险", "(三)可能面对的风险", "(4)可能面对的风险", "4 可能面对的风险"):
            header = "第五节 管理层讨论与分析"
            with self.document([header, "六、公司未来发展的展望", "前半段、"],
                               [header, "续行正文。", "3 经营计划", "计划内容。"],
                               [header, "下一页正文。", risk, "风险描述。"]) as doc:
                lines = list(sections.iter_management_lines(doc))
                self.assertEqual(sum(normalize_text(t) == normalize_text(header) for _, t, _ in lines), 1)
                texts = [lines[i][1] for i in sections.resolve_section_ranges(lines)]
                self.assertIn("续行正文。", texts)
                self.assertEqual(texts[-1], "下一页正文。")
        for title in ("（二）2025 年的经营计划", "（三）经营计划与措施", "3 经营计划"):
            self.assertEqual(sections.classify_heading(title), "plan")
        self.assertEqual(sections.classify_heading("2 公司发展战略"), "outlook")

    def test_preserve_only_verified_quotes_outside_outlook(self) -> None:
        self.document(["管理层讨论与分析", "未来展望", "年度正文。", "（四）可能面对的风险",
                       "风险描述。", "公司将完善", "相关措施。"]).close()
        self.assertEqual(len(self.chunks()), 1)
        path = self.root / "plans/000001.json"
        plan = dict(report_id="1", source_page=1, source_quote="公司将完善相关措施。")
        save_json(path, dict(plans=[plan]))
        chunks = self.chunks()
        self.assertEqual(chunks[-1]["kind"], "evidence")
        self.assertNotIn("风险描述", str(chunks))
        save_json(path, dict(plans=[dict(plan, source_quote="错引")]))
        with self.assertRaisesRegex(ValueError, "原句未命中"):
            self.chunks()

    def test_target_shift_retains_only_the_matching_report(self) -> None:
        save_json(self.root / "plans/000001.json", dict(plans=[]))
        save_json(self.root / "ledgers/2025.json", dict(companies=[
            dict(code="000001", result_report_id="1", target_shift=dict(next_page=12, next_quote="后续计划。"))
        ]))
        row = dict(code="000001", year=2025, announcement_id="1")
        self.assertEqual(sections.published_quotes(row), [(12, "后续计划。")])
        self.assertFalse(sections.published_quotes(dict(row, announcement_id="2")))

    def test_health_identifies_long_but_incomplete_context(self) -> None:
        chunks = [dict(source_page=12, kind="outlook", lines=[["业务正文。" * 50, []]]),
                  dict(source_page=17, kind="outlook", lines=[["第五节管理层讨论与分析", []]])]
        alerts = sync._slice_warnings(chunks, [(12, "3 经营计划", []), (16, "第四节 公司治理、环境和社会", [])])
        self.assertEqual(alerts, {"计划标题缺少计划切片", "切片页码跳变（相邻间隔至少5页）",
                                  "疑似越界至治理章", "疑似页眉截断"})
        self.assertFalse(sync._slice_warnings(chunks[:1], [(12, "未来展望", [])]))

    def test_combined_financial_columns_and_continuation(self) -> None:
        for title in ("合并及母公司利润表", "合并利润表和母公司利润表", "合并利润表和利润表"):
            with self.document([title, "本集团 本公司", "营业收入 100 80"],
                               [title + " - 续", "净利润 50 40"],
                               ["证券 SECURITIES 35", "合并及母公司现金流量表", "其他内容"]) as doc:
                income = sections.table_pages(doc, range(1, 4), income=True)
                self.assertEqual(list(income), [1, 2])
                self.assertIn("净利润", normalize_text(income[2]))
        with self.document(["合并利润表和利润表2024", "错位正文。", "营业收入"]) as doc:
            self.assertFalse(sections.table_pages(doc, range(1, 2), income=True))

    def test_plan_with_restarted_numbering_and_shared_governance_page(self) -> None:
        self.document(["第三节 管理层讨论与分析", "六、公司未来发展的展望", "(三) 经营计划",
                       "√适用", "（一）产品技术方面"],
                      ["将提升研发能力。", "（二）人才规划方面", "将加快培养。", "(四)其他",
                       "第四节", "公司治理、环境和社会", "治理内容。"]).close()
        plans = [c for c in self.chunks() if c["kind"] == "plan"]
        self.assertEqual([c["source_page"] for c in plans], [1, 2])
        self.assertIn("将加快培养", str(plans))
        context = sections.build_result_context(dict(announcement_id="1", sha256=compute_sha256(self.pdf)))
        self.assertIn("将加快培养", context)
        self.assertNotIn("治理内容", context)
