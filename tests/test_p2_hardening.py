"""二期工程收口回归单测：并行全哈希 verify、防篡改注入、太保 ESG 截断、版本索引与安全 cache-gc。"""

from __future__ import annotations

import io
import os
import unittest
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

import fitz
from jsonschema import ValidationError

from bingduoduo import cache_gc, cli, config, schemas, sections, verify
from bingduoduo.config import (
    MANIFEST_PATH,
    SECTIONS_INDEX_PATH,
    compute_sha256,
    load_json,
    save_json,
)


def _write_pdf(path: Path, pages: list[list[str | tuple[float, str]]],
               toc: list[list[Any]] | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for items in pages:
        page = doc.new_page()
        for idx, item in enumerate(items):
            y, text = item if isinstance(item, tuple) else (60 + 24 * idx, item)
            page.insert_text((40, y), text, fontname="china-s", fontsize=11)
    if toc:
        doc.set_toc(toc)
    doc.save(str(path))
    doc.close()
    return path


def _fake_snapshots(codes: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    capco = {
        "standard": "测试行业分类",
        "as_of": "2026-06-30",
        "source": {"sha256": "0" * 64},
        "mappings": {
            code: {"sector_code": "C", "sector_name": "制造业", "industry_code": "38", "industry_name": "电气机械"}
            for code in codes
        },
    }
    csi = {
        "standard": "测试宽基指数",
        "as_of": "2026-12-15",
        "source": {},
        "mappings": {code: "沪深300" for code in codes},
    }
    return capco, csi


class ParallelVerifyAndTamperTests(unittest.TestCase):
    """覆盖 verify.py 并行/单进程等价性与防篡改故障注入（含 utime 伪造 1 字节）。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sandbox = self._build_sandbox(self.root / "verify_box")

    def _build_sandbox(self, box: Path) -> dict[str, Any]:
        pdf_dir = box / "pdf"
        plans_dir = box / "plans"
        ledgers_dir = box / "ledgers"
        for d in (pdf_dir, plans_dir, ledgers_dir):
            d.mkdir(parents=True, exist_ok=True)

        companies = [
            ("600001", "甲公司", "org1"),
            ("600002", "乙公司", "org2"),
            ("600003", "丙公司", "org3"),
        ]
        reports = []
        coverage = []
        sec_index = []
        ledger_companies = []

        rid_seq = 900001
        for code, name, _ in companies:
            rid_2024 = str(rid_seq)
            rid_2025 = str(rid_seq + 1)
            rid_seq += 2

            p2024 = _write_pdf(
                pdf_dir / f"{rid_2024}.pdf",
                [[f"{name} 2024年年度报告", f"{name}计划2025年实现营业收入100亿元。"]],
            )
            p2025 = _write_pdf(
                pdf_dir / f"{rid_2025}.pdf",
                [[f"{name} 2025年年度报告", f"{name}2025年实际实现营业收入108亿元，2026年计划稳健增长。"]],
            )
            sha_2024 = compute_sha256(p2024)
            sha_2025 = compute_sha256(p2025)

            r2024 = {
                "code": code, "company": name, "year": 2024, "title": f"{name}2024年年度报告",
                "announcement_id": rid_2024, "disclosure_date": "2025-03-20",
                "url": f"https://static.cninfo.com.cn/finalpage/2025-03-20/{rid_2024}.PDF",
                "sha256": sha_2024, "pages": 1,
            }
            r2025 = {
                "code": code, "company": name, "year": 2025, "title": f"{name}2025年年度报告",
                "announcement_id": rid_2025, "disclosure_date": "2026-03-20",
                "url": f"https://static.cninfo.com.cn/finalpage/2026-03-20/{rid_2025}.PDF",
                "sha256": sha_2025, "pages": 1,
            }
            reports.extend([r2024, r2025])
            coverage.extend([
                {"code": code, "year": 2024, "status": "无可核对计划", "reason": "无上年计划"},
                {"code": code, "year": 2025, "status": "已对账", "reason": "已有年度账本"},
            ])
            sec_index.extend([
                dict(r2024, version=sections.SECTION_CACHE_VERSION,
                     sections=[{"kind": "plan", "title": "经营计划", "first": 1, "last": 1}], chunks=1),
                dict(r2025, version=sections.SECTION_CACHE_VERSION,
                     sections=[{"kind": "plan", "title": "经营计划", "first": 1, "last": 1}], chunks=1),
            ])

            plan_quote = f"{name}计划2025年实现营业收入100亿元。"
            result_quote = f"{name}2025年实际实现营业收入108亿元，2026年计划稳健增长。"
            save_json(plans_dir / f"{code}.json", {
                "schema_version": "1.0",
                "company": {"code": code, "name": name},
                "plans": [{
                    "report_year": 2024, "planning_year": 2025, "report_id": rid_2024,
                    "topic": "营业收入", "plan_summary": "计划实现营收100亿元",
                    "source_page": 1, "source_quote": plan_quote,
                    "target_type": "数值",
                }],
            })
            ledger_companies.append({
                "code": code, "plan_report_id": rid_2024, "result_report_id": rid_2025,
                "score": None,
                "target_shift": {
                    "topic": "营业收入", "summary": "由量化营收目标转为稳健增长",
                    "question": "下年是否恢复量化目标",
                    "before_page": 1, "before_quote": plan_quote,
                    "next_page": 1, "next_quote": "2026年计划稳健增长。",
                },
                "items": [{
                    "id": f"{code}-2025-01", "metric": "营业收入",
                    "target": "100亿元", "actual": "108亿元", "status": "达标",
                    "plan_page": 1, "plan_quote": plan_quote,
                    "result_page": 1, "result_quote": result_quote,
                    "target_type": "数值", "counts_in_summary": True,
                    "parent_id": None,
                    "evaluation": {
                        "kind": "scale", "operator": ">=", "target_value": 100.0,
                        "actual_value": 108.0, "unit": "亿元",
                        "is_approx": False, "is_expired": True,
                    },
                }],
            })

        cfg_path = box / "companies.json"
        save_json(cfg_path, {
            "first_year": 2024, "last_year": 2025, "disclosures_until": "2026-04-01",
            "companies": [
                {"code": c, "name": n, "org_id": oid, "exchange": "sse", "market": "A股"}
                for c, n, oid in companies
            ],
        })
        manifest_path = box / "reports.json"
        save_json(manifest_path, {"as_of": "2026-04-01", "reports": reports, "coverage": coverage})
        index_path = box / "sections.json"
        save_json(index_path, sec_index)
        ledger_path = ledgers_dir / "2025.json"
        save_json(ledger_path, {
            "schema_version": "2.0", "execution_year": 2025,
            "plan_report_year": 2024, "result_report_year": 2025,
            "companies": ledger_companies,
        })
        return {
            "box": box, "pdf_dir": pdf_dir, "config": cfg_path, "manifest": manifest_path,
            "index": index_path, "plans": plans_dir, "ledgers": ledgers_dir,
            "codes": [c for c, _, _ in companies], "target_pdf": pdf_dir / "900001.pdf",
        }

    def _run_box_verify(self, *, workers: int) -> tuple[int, str]:
        sb = self.sandbox
        out, err = io.StringIO(), io.StringIO()
        # 仅 patch config.PDF_CACHE_DIR，不 patch verify.pdf_path_for / fitz.open，确保 workers=4 真实走并行池。
        with patch.object(config, "PDF_CACHE_DIR", sb["pdf_dir"]), \
                patch.object(verify, "CACHE_DIR", sb["box"] / "cache"), \
                patch.object(verify, "snapshots", return_value=_fake_snapshots(sb["codes"])), \
                redirect_stdout(out), redirect_stderr(err):
            code = verify.run_verify(
                skip_pdf_check=False,
                config=sb["config"],
                manifest_path=sb["manifest"],
                index=sb["index"],
                plans=sb["plans"],
                ledgers=sb["ledgers"],
                workers=workers,
            )
        return code, out.getvalue() + err.getvalue()

    def test_parallel_and_single_process_verify_equivalence(self) -> None:
        pool_calls = 0
        real_pool = ProcessPoolExecutor

        def tracked_pool(*args: Any, **kwargs: Any) -> ProcessPoolExecutor:
            nonlocal pool_calls
            pool_calls += 1
            return real_pool(*args, **kwargs)

        with patch.object(verify, "ProcessPoolExecutor", side_effect=tracked_pool):
            code_single, out_single = self._run_box_verify(workers=1)
            self.assertEqual(code_single, 0, out_single)
            self.assertEqual(pool_calls, 0)

            code_parallel, out_parallel = self._run_box_verify(workers=4)
            self.assertEqual(code_parallel, 0, out_parallel)
            self.assertEqual(pool_calls, 1)

        self.assertEqual(out_single, out_parallel)
        self.assertIn("6/6 份 SHA-256 校验通过", out_parallel)

    def test_parallel_verify_catches_in_place_1byte_utime_tamper(self) -> None:
        """同长度 1 字节原位篡改 PDF + os.utime 纳秒还原后，并行全哈希必须 100% 拦截。"""
        target: Path = self.sandbox["target_pdf"]
        original_bytes = target.read_bytes()
        st_before = target.stat()
        try:
            offset = len(original_bytes) // 2
            with target.open("r+b") as fh:
                fh.seek(offset)
                b = fh.read(1)
                fh.seek(offset)
                fh.write(bytes([b[0] ^ 0x01]))
            os.utime(target, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))

            st_after = target.stat()
            self.assertEqual(
                (st_after.st_size, st_after.st_ino, st_after.st_mtime_ns),
                (st_before.st_size, st_before.st_ino, st_before.st_mtime_ns),
            )
            code, output = self._run_box_verify(workers=4)
            self.assertEqual(code, 1, output)
            self.assertIn("PDF SHA-256 哈希不匹配", output)
        finally:
            target.write_bytes(original_bytes)

    def test_parallel_verify_catches_single_char_quote_tamper(self) -> None:
        """计划引文与对账实绩引文各篡改 1 个汉字时，并行模式均须 100% 拦截。"""
        plan_file = self.sandbox["plans"] / "600001.json"
        orig_plan = load_json(plan_file)
        try:
            mutated = load_json(plan_file)
            mutated["plans"][0]["source_quote"] = mutated["plans"][0]["source_quote"].replace("计划", "篡划", 1)
            save_json(plan_file, mutated)
            code, output = self._run_box_verify(workers=4)
            self.assertEqual(code, 1, output)
            self.assertIn("未命中原句", output)
        finally:
            save_json(plan_file, orig_plan)

        ledger_file = self.sandbox["ledgers"] / "2025.json"
        orig_ledger = load_json(ledger_file)
        try:
            mutated_l = load_json(ledger_file)
            mutated_l["companies"][0]["items"][0]["result_quote"] = (
                mutated_l["companies"][0]["items"][0]["result_quote"].replace("实际", "篡际", 1)
            )
            save_json(ledger_file, mutated_l)
            code, output = self._run_box_verify(workers=4)
            self.assertEqual(code, 1, output)
            self.assertIn("未命中原句", output)
        finally:
            save_json(ledger_file, orig_ledger)

    def test_verify_invalid_workers_and_cli_parsing(self) -> None:
        with self.assertRaisesRegex(ValueError, "正整数"):
            self._run_box_verify(workers=0)
        parser = cli.build_parser()
        v_args = parser.parse_args(["verify", "--workers", "4"])
        self.assertEqual(v_args.workers, 4)
        gc_default = parser.parse_args(["cache-gc"])
        self.assertFalse(gc_default.apply)
        gc_apply = parser.parse_args(["cache-gc", "--apply"])
        self.assertTrue(gc_apply.apply)


class TaibaoEsgTruncationRegressionTests(unittest.TestCase):
    """覆盖 601601 中国太保 7 / 环境、社会和治理（ESG）及半角 (ESG) 不再提前截断展望页。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_inline_esg_subsection_fullwidth_and_halfwidth_do_not_truncate_outlook(self) -> None:
        for idx, esg_heading in enumerate(("环境、社会和治理（ESG）", "环境、社会和治理(ESG)"), 1):
            with self.subTest(esg_heading=esg_heading):
                pdf = _write_pdf(
                    self.root / f"taibao_{idx}.pdf",
                    [
                        [(40, "目录"), (70, "经营业绩回顾与分析"), (95, "内含价值")],
                        [
                            (28, "经营业绩"),
                            (41, "经营业绩回顾与分析"),
                            (120, "1 业务概览"),
                            (150, "报告期内寿险与产险业务稳健发展。"),
                        ],
                        [
                            (28, "经营业绩"),
                            (41, "经营业绩回顾与分析"),
                            (56, "7"),
                            (121, esg_heading),
                            (168, "一、ESG 管理"),
                            (200, "公司持续推进绿色低碳转型与责任投资。"),
                        ],
                        [
                            (28, "经营业绩"),
                            (41, "经营业绩回顾与分析"),
                            (197, "9 未来展望"),
                            (240, "二、公司发展战略及经营计划"),
                            (280, "公司将坚持稳中求进总基调，推进高质量发展。"),
                        ],
                        [
                            (28, "经营业绩"),
                            (41, "内含价值"),
                            (124, "太保集团内含价值报告正文。"),
                        ],
                    ],
                    toc=[
                        [1, "目录", 1],
                        [2, "经营业绩回顾与分析", 2],
                        [2, "内含价值", 5],
                    ],
                )
                row = {
                    "code": "601601", "company": "中国太保", "year": 2025,
                    "announcement_id": f"88000{idx}", "sha256": compute_sha256(pdf),
                }
                cache_dir = self.root / f"sec_cache_{idx}"
                out_index = self.root / f"sections_{idx}.json"
                with patch.object(sections, "pdf_path_for", return_value=pdf), \
                        patch.object(sections, "SECTIONS_CACHE_DIR", cache_dir), \
                        patch.object(sections, "CURATED_PLANS_DIR", self.root / "empty_plans"), \
                        patch.object(sections, "CURATED_LEDGERS_DIR", self.root / "empty_ledgers"):
                    with fitz.open(pdf) as doc:
                        lines = list(sections.iter_management_lines(doc))
                        self.assertEqual({p for p, _, _ in lines}, {2, 3, 4})
                    rc = sections.run_sections([row], out_index)
                    self.assertEqual(rc, 0)
                saved = load_json(out_index)
                self.assertEqual(len(saved), 1)
                self.assertEqual(saved[0]["version"], sections.SECTION_CACHE_VERSION)
                self.assertEqual({s["first"] for s in saved[0]["sections"]}, {4})
                cached = load_json(cache_dir / f"{row['announcement_id']}.json")
                text = "".join(t for ch in cached["chunks"] for t, _ in ch["lines"])
                self.assertIn("坚持稳中求进总基调", text)
                self.assertNotIn("太保集团内含价值报告正文", text)

    def test_true_next_major_esg_chapter_still_terminates_mdna(self) -> None:
        """真正的「第四章 环境、社会与治理(ESG)」大章仍须正常终止管理层讨论与分析。"""
        pdf = _write_pdf(
            self.root / "true_esg_chapter.pdf",
            [
                [(60, "第三章 管理层讨论与分析"), (100, "未来展望"), (140, "公司计划稳健扩张。")],
                [(60, "第四章 环境、社会与治理(ESG)"), (100, "ESG 独立章节正文。")],
            ],
        )
        with fitz.open(pdf) as doc:
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual({p for p, _, _ in lines}, {1})


class CacheGcSafetyTests(unittest.TestCase):
    """覆盖 cache-gc Keep Set 铁律、dry-run 0 删除、锁定缺失中止与历史目录保护。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "cache"
        self.pdf_dir = self.cache / "pdf"
        self.sec_dir = self.cache / "sections"
        self.plans_dir = self.root / "plans"
        self.ledgers_dir = self.root / "ledgers"
        for d in (
            self.pdf_dir, self.sec_dir, self.plans_dir, self.ledgers_dir,
            self.cache / "verified/plan-600001-2024",
            self.cache / "stages/600001/2024/pdf",
            self.cache / "agent_batch_b9/responses",
            self.cache / "b3/logs",
        ):
            d.mkdir(parents=True, exist_ok=True)

        # 锁定 PDF：1001、1002（manifest），1003（reviews 别名，磁盘不存在），1004（仅在 plans/reviews）
        for rid, size in (("1001", 1024), ("1002", 2048)):
            (self.pdf_dir / f"{rid}.pdf").write_bytes(b"P" * size)
            save_json(self.pdf_dir / f"{rid}.json", {"code": "600001", "company": "甲公司", "year": 2024})
            save_json(self.sec_dir / f"{rid}.json", {"version": "9.9", "chunks": []})
        # 孤儿 PDF + sidecar + section
        for rid, size in (("9001", 4096), ("9002", 8192)):
            (self.pdf_dir / f"{rid}.pdf").write_bytes(b"O" * size)
            save_json(self.pdf_dir / f"{rid}.json", {"code": "999999", "company": "淘汰公司", "year": 2024})
            save_json(self.sec_dir / f"{rid}.json", {"version": "9.3", "chunks": []})

        # 历史批跑与断点留痕文件（严禁触碰）
        self.protected_files = [
            self.cache / "verified/plan-600001-2024/abc.json",
            self.cache / "stages/600001/2024/pdf/def.json",
            self.cache / "agent_batch_b9/responses/plan-600001-2024.json",
            self.cache / "b3/logs/run.json",
        ]
        for f in self.protected_files:
            f.write_text('{"keep": true}\n', encoding="utf-8")

        self.manifest_path = self.root / "reports.json"
        save_json(self.manifest_path, {
            "reports": [
                {"announcement_id": "1001", "code": "600001", "year": 2024},
                {"announcement_id": "1002", "code": "600001", "year": 2025},
            ]
        })
        self.reviews_path = self.root / "pdf_identity_reviews.json"
        save_json(self.reviews_path, {"deadbeef": {"announcement_ids": ["1002", "1003"]}})
        save_json(self.plans_dir / "600001.json", {"plans": [{"report_id": "1001"}]})
        save_json(self.ledgers_dir / "2025.json", {
            "companies": [{"plan_report_id": "1001", "result_report_id": "1002"}]
        })

    def _kwargs(self) -> dict[str, Path]:
        return {
            "manifest_path": self.manifest_path,
            "reviews_path": self.reviews_path,
            "plans_dir": self.plans_dir,
            "ledgers_dir": self.ledgers_dir,
            "pdf_dir": self.pdf_dir,
            "sections_cache_dir": self.sec_dir,
        }

    def test_dry_run_deletes_nothing_and_apply_deletes_only_orphans(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cache_gc.run_cache_gc(apply=False, **self._kwargs())
        self.assertEqual(rc, 0)
        self.assertIn("孤儿 PDF 2 份", buf.getvalue())
        # dry-run 不得删除任何文件
        self.assertTrue((self.pdf_dir / "9001.pdf").is_file())
        self.assertTrue((self.pdf_dir / "9002.pdf").is_file())

        # apply 仅删除孤儿 PDF / sidecar / section，保留锁定与全部历史批跑目录
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = cache_gc.run_cache_gc(apply=True, **self._kwargs())
        self.assertEqual(rc2, 0)
        for rid in ("1001", "1002"):
            self.assertTrue((self.pdf_dir / f"{rid}.pdf").is_file())
            self.assertTrue((self.pdf_dir / f"{rid}.json").is_file())
            self.assertTrue((self.sec_dir / f"{rid}.json").is_file())
        for rid in ("9001", "9002"):
            self.assertFalse((self.pdf_dir / f"{rid}.pdf").exists())
            self.assertFalse((self.pdf_dir / f"{rid}.json").exists())
            self.assertFalse((self.sec_dir / f"{rid}.json").exists())
        for f in self.protected_files:
            self.assertTrue(f.is_file(), f"受保护目录文件被误删：{f}")

    def test_missing_locked_pdf_aborts_without_deleting_anything(self) -> None:
        (self.pdf_dir / "1001.pdf").unlink()
        with self.assertRaisesRegex(ValueError, "锁定 PDF 在磁盘缺失"):
            cache_gc.run_cache_gc(apply=True, **self._kwargs())
        # 即使存在孤儿文件，中止时也绝对不删除任何文件
        self.assertTrue((self.pdf_dir / "9001.pdf").is_file())
        self.assertTrue((self.pdf_dir / "9002.pdf").is_file())
        self.assertTrue((self.sec_dir / "9001.json").is_file())


class SectionsVersionAndPrecompiledSchemaTests(unittest.TestCase):
    """覆盖 sections.json version 字段 100% 完整性与预编译 Schema 校验器语义保持。"""

    def test_sections_index_version_completeness(self) -> None:
        manifest = load_json(MANIFEST_PATH)
        sec_index = load_json(SECTIONS_INDEX_PATH)
        self.assertEqual(len(sec_index), len(manifest["reports"]))
        self.assertGreaterEqual(len(sec_index), 1529)
        for entry in sec_index:
            self.assertIn("version", entry, f"缺少 version 字段：{entry.get('announcement_id')}")
            if entry.get("text_issue"):
                self.assertTrue(
                    entry["version"] is None or (isinstance(entry["version"], str) and bool(entry["version"]))
                )
            else:
                self.assertIsInstance(entry["version"], str)
                self.assertTrue(entry["version"].strip())

    def test_precompiled_validators_preserve_validation_error(self) -> None:
        with self.assertRaises(ValidationError):
            schemas.validate_companies_config({"first_year": 2021})
        with self.assertRaises(ValidationError):
            schemas.validate_plan_file({"schema_version": "1.0", "company": {"code": "bad", "name": "x"}, "plans": []})
        with self.assertRaises(ValidationError):
            schemas.validate_ledger_file({"schema_version": "2.0", "execution_year": 2025})


if __name__ == "__main__":
    unittest.main()
