"""Batch 9 曾用名严格身份核验回归单测（纯合成 PDF，不依赖外部缓存）。"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fitz

from bingduoduo import collect
from bingduoduo.config import compute_sha256, save_json


class Batch9FormerNameIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pdf = self.root / "1212840883.pdf"

    def _write_pdf(self, pages: list[list[str]]) -> tuple[Path, str]:
        doc = fitz.open()
        for lines in pages:
            page = doc.new_page()
            for idx, text in enumerate(lines):
                page.insert_text((40, 60 + 30 * idx), text, fontname="china-s")
        doc.save(self.pdf)
        doc.close()
        return self.pdf, compute_sha256(self.pdf)

    def _valid_pages(
        self,
        *,
        cover_name: str = "上海力盛赛车文化股份有限公司",
        cover_year: int = 2021,
        header_name: str = "上海力盛赛车文化股份有限公司",
        header_year: int = 2021,
        stock_code: str = "002858",
        include_code: bool = True,
        short_name: str = "力盛赛车",
        audit_name: str = "上海力盛赛车文化股份有限公司",
        audit_year: int = 2021,
    ) -> list[list[str]]:
        code_lines = [
            f"{header_name}{header_year} 年年度报告全文",
            "第二节 公司简介和主要财务指标",
            f"股票简称 {short_name}",
            f"公司的中文名称 {cover_name}",
        ]
        if include_code:
            code_lines.insert(3, f"股票代码 {stock_code}")
        return [
            [f"{cover_name}{cover_year} 年年度报告全文", f"{cover_name} {cover_year} 年年度报告"],
            [f"{header_name}{header_year} 年年度报告全文", "第一节 重要提示、目录和释义"],
            ["目录"],
            ["释义"],
            ["释义续"],
            ["公司概览"],
            code_lines,
            [
                f"{header_name}{header_year} 年年度报告全文",
                "一、审计意见",
                f"我们审计了{audit_name}（以下简称{short_name}公司）财务报表，",
                f"包括{audit_year}年12月31日的合并及母公司资产负债表。",
            ],
            ["财务报表"],
            ["财务报表附注"],
        ]

    def _make_row_and_review(self, sha: str) -> tuple[dict[str, object], dict[str, object]]:
        row: dict[str, object] = {
            "code": "002858",
            "company": "力盛体育",
            "year": 2021,
            "title": "力盛体育：2021年年度报告",
            "announcement_id": "1212840883",
            "disclosure_date": "2022-04-08",
            "url": "https://static.cninfo.com.cn/finalpage/2022-04-08/1212840883.PDF",
        }
        review: dict[str, object] = {
            "announcement_ids": ["1212840883"],
            "code": "002858",
            "company": "力盛体育",
            "year": 2021,
            "pages": 10,
            "cover_page": 1,
            "cover": "上海力盛赛车文化股份有限公司 2021年年度报告 002858",
            "header_page": 2,
            "code_page": 7,
            "statement_page": 8,
            "statement_type": "审计意见",
            "issuer": "上海力盛赛车文化股份有限公司",
            "former_name": "上海力盛赛车文化股份有限公司",
            "former_short_name": "力盛赛车",
            "sha256": sha,
            "note": "公司更名曾用名复核",
        }
        return row, review

    def test_former_name_positive_pass_without_text_issue(self) -> None:
        """正例：SHA-256、曾用名（封面/页眉/简介/审计意见）、股票代码及年份全匹配时放行且不标 text_issue。"""
        pdf, sha = self._write_pdf(self._valid_pages())
        row, review = self._make_row_and_review(sha)
        with fitz.open(pdf) as doc:
            collect.check_review(doc, row, review, file_sha=sha)
            with patch.dict(collect.FORMER_NAME_REVIEWS, {sha: review}, clear=True):
                self.assertEqual(collect._check_identity(doc, row, file_sha=sha), 10)
        save_json(pdf.with_suffix(".json"), {**row, "sha256": sha})
        with patch.object(collect, "pdf_path_for", return_value=pdf), \
                patch.dict(collect.IDENTITY_REVIEWS, {}, clear=True), \
                patch.dict(collect.FORMER_NAME_REVIEWS, {sha: review}, clear=True):
            cached = collect.cache_report(row)
        self.assertNotIn("error", cached)
        self.assertNotIn("text_issue", cached)
        self.assertEqual(cached["pages"], 10)
        self.assertEqual(cached["sha256"], sha)

    def test_former_name_rejects_tampered_sha256(self) -> None:
        """反例 1：文件 SHA-256 篡改或不匹配时严格拦截。"""
        pdf, sha = self._write_pdf(self._valid_pages())
        row, review = self._make_row_and_review(sha)
        wrong_sha = "0" * 64
        with fitz.open(pdf) as doc:
            with self.assertRaisesRegex(ValueError, "曾用名原件与身份复核记录不符"):
                collect.check_review(doc, row, review, file_sha=wrong_sha)
            with self.assertRaisesRegex(ValueError, "曾用名原件与身份复核记录不符"):
                collect.check_review(doc, row, {**review, "sha256": wrong_sha}, file_sha=sha)
            with self.assertRaisesRegex(ValueError, "曾用名原件与身份复核记录不符"):
                collect.check_review(doc, row, review)
            # 登记的是篡改后的哈希时，真实 PDF 计算出的 sha 无法命中曾用名复核分支，被默认身份校验拦截。
            with patch.dict(collect.IDENTITY_REVIEWS, {}, clear=True), \
                    patch.dict(collect.FORMER_NAME_REVIEWS, {wrong_sha: {**review, "sha256": wrong_sha}}, clear=True):
                with self.assertRaises(collect.IdentityError):
                    collect._check_identity(doc, row, file_sha=sha)

    def test_former_name_rejects_mismatched_former_name(self) -> None:
        """反例 2：封面、页眉或审计意见中的曾用名不符时严格拦截。"""
        for overrides, msg in (
            ({"cover_name": "上海其他赛车文化股份有限公司"}, "封面或页眉"),
            ({"header_name": "上海其他赛车文化股份有限公司"}, "封面或页眉"),
            ({"audit_name": "上海其他赛车文化股份有限公司"}, "审计意见"),
            ({"cover_year": 2022}, "封面或页眉"),
            ({"audit_year": 2022}, "审计意见"),
        ):
            pdf, sha = self._write_pdf(self._valid_pages(**overrides))
            row, review = self._make_row_and_review(sha)
            with fitz.open(pdf) as doc:
                with self.assertRaisesRegex(ValueError, msg):
                    collect.check_review(doc, row, review, file_sha=sha)

        # 登记配置中的 former_name 与正文/issuer 不符同样拒绝。
        pdf, sha = self._write_pdf(self._valid_pages())
        row, review = self._make_row_and_review(sha)
        with fitz.open(pdf) as doc:
            for change in (
                {"former_name": "上海伪造文化股份有限公司"},
                {"former_name": "上海伪造文化股份有限公司", "issuer": "上海伪造文化股份有限公司",
                 "cover": "上海伪造文化股份有限公司 2021年年度报告 002858"},
                {"former_short_name": "伪造简称"},
            ):
                with self.assertRaises(ValueError):
                    collect.check_review(doc, row, {**review, **change}, file_sha=sha)

    def test_former_name_rejects_missing_or_wrong_stock_code(self) -> None:
        """反例 3：PDF 缺少股票代码或股票代码不匹配时严格拦截。"""
        for overrides in ({"include_code": False}, {"stock_code": "002999"}):
            pdf, sha = self._write_pdf(self._valid_pages(**overrides))
            row, review = self._make_row_and_review(sha)
            with fitz.open(pdf) as doc:
                with self.assertRaisesRegex(ValueError, "股票代码"):
                    collect.check_review(doc, row, review, file_sha=sha)

    def test_registered_002858_review_isolation(self) -> None:
        """002858 2021 登记在曾用名集合中，不污染文字层异常集合且不弱化既有两项复核。"""
        sha = "9b7ab3dd59072aed627917cc8311c1170cbec634e78d40e418801bb1f4d3a298"
        self.assertIn(sha, collect.FORMER_NAME_REVIEWS)
        self.assertNotIn(sha, collect.IDENTITY_REVIEWS)
        entry = collect.FORMER_NAME_REVIEWS[sha]
        self.assertEqual(entry["code"], "002858")
        self.assertEqual(entry["year"], 2021)
        self.assertEqual(entry["announcement_ids"], ["1212840883"])
        self.assertEqual(entry["former_name"], "上海力盛赛车文化股份有限公司")
        self.assertEqual(entry["sha256"], sha)
        # 既有两份文字层异常原件仍在 IDENTITY_REVIEWS 中
        self.assertEqual(len(collect.IDENTITY_REVIEWS), 2)


if __name__ == "__main__":
    unittest.main()
