"""M3 核心保护的离线冒烟测试。"""

from __future__ import annotations

import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from bingduoduo import collect, publish, sync
from bingduoduo.config import load_config, load_json, save_json
from bingduoduo.extract import BudgetExceeded, Engine
from bingduoduo.sections import table_pages
from bingduoduo.verify import company_documents


class HardeningTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_limits_and_retry(self) -> None:
        now = [0.0]
        limiter = collect.RateLimiter(clock=lambda: now[0], sleep=lambda t: now.append(t))
        limiter.wait()
        limiter.wait()
        self.assertEqual(now, [0, 1])
        delay = Mock()
        response = requests.Response()
        response.status_code = 429
        response.headers["Retry-After"] = "6"
        fn = Mock(side_effect=[requests.HTTPError(response=response), requests.Timeout(), 1])
        self.assertEqual(collect._retry(fn, sleep=delay, jitter=lambda: 0), 1)
        self.assertEqual([c.args for c in delay.call_args_list], [(6,), (2,)])
        response.status_code = 403
        fn = Mock(side_effect=requests.HTTPError(response=response))
        with self.assertRaises(requests.HTTPError):
            collect._retry(fn, sleep=delay)
        fn.assert_called_once()

    @patch("bingduoduo.collect.QUERY_LIMIT")
    @patch("bingduoduo.collect.requests.post")
    def test_empty_and_stalled_catalog(self, post: Mock, limiter: Mock) -> None:
        cfg = load_config()
        for items in ([], [dict(announcementId="1", announcementTitle="摘要")]):
            post.return_value.json.return_value = dict(hasMore=True, announcements=items)
            with self.assertRaisesRegex(ValueError, "空数据|停滞"):
                collect.discover_reports(cfg.companies[0], cfg)
        self.assertEqual(limiter.wait.call_count, 3)

    def test_atomic_rollback(self) -> None:
        src, dest = self.root / "暂存", self.root / "正式"
        src.mkdir()
        dest.mkdir()
        (src / "新版").touch()
        (dest / "旧版").touch()
        extra = self.root / "新增"
        extra.touch()
        journal = self.root / "journal.json"
        with self.assertRaises(OSError):
            publish.commit_paths([(src, dest), (extra, self.root / "缺失目录/文件")], journal)
        self.assertTrue((dest / "旧版").exists())
        self.assertFalse(journal.exists())
        publish.commit_paths([(src, dest)], journal)
        self.assertTrue((dest / "新版").exists())

    @patch("bingduoduo.extract.deepseek_settings", return_value={
        "DEEPSEEK_BASE_URL": "https://api.deepseek.com", "DEEPSEEK_MODEL": "deepseek-flash",
    })
    def test_budget_before_chat(self, settings: Mock) -> None:
        engine = Engine(cache=self.root, max_cost_rmb="0")
        with patch.object(engine, "chat") as chat, self.assertRaises(BudgetExceeded):
            engine.batch("plan", "000001", 2025, [], "测试", dict)
        chat.assert_not_called()
        self.assertEqual(engine.reserved_micro, 0)

    def test_stage_resume_and_change(self) -> None:
        fn = Mock(side_effect=[ValueError("失败"), 2, 3])
        with patch.object(sync, "CACHE_DIR", self.root):
            with self.assertRaises(ValueError):
                sync._checkpoint("000001", 2025, "pdf", {}, fn)
            for i in (2, 2, 3):
                self.assertEqual(sync._checkpoint("000001", 2025, "pdf", {} if i == 2 else {"v": i}, fn), i)
        self.assertEqual(fn.call_count, 3)

    def test_listing_and_disclosure(self) -> None:
        company = replace(load_config().companies[0], listed_date="2024-01-01")
        save_json(self.root / "companies.json", dict(first_year=2023, last_year=2025,
                  disclosures_until="2026-01-01", companies=[asdict(company)]))
        save_json(self.root / "reports.json", {"reports": [dict(code=company.code, year=2024)]})
        with patch.object(sync, "CACHE_DIR", self.root):
            sync._coverage(self.root, Mock(ledgers=self.root / "ledgers", reasons={}), {}, (company,))
        self.assertEqual([r["status"] for r in load_json(self.root / "coverage.json")],
                         ["尚未上市", "无可核对计划", "未披露"])

    def test_income_continuation_and_parent(self) -> None:
        pages = [Mock(), Mock()]
        pages[0].get_text.return_value = "前表\n合并利润表\n单位：万元\n利息净收入（1）"
        pages[1].get_text.return_value = "单位：元\n保险服务收入 -2\n净利润\n母公司利润表\n后表"
        result = table_pages(pages, range(1, 3), income=True)
        self.assertEqual(result[1], "合并利润表\n单位：万元\n利息净收入（1）")
        self.assertEqual(result[2], "单位：元\n保险服务收入 -2\n净利润\n")

    @patch("bingduoduo.verify.fitz.open")
    def test_scoped_pdf_close(self, opened: Mock) -> None:
        with self.assertRaises(ValueError), company_documents() as get_doc:
            self.assertIs(get_doc("1"), get_doc("1"))
            raise ValueError("中止核验")
        opened.return_value.close.assert_called_once()
