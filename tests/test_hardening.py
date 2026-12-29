"""M3 核心保护的离线冒烟测试。"""

from __future__ import annotations

import unittest
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from bingduoduo import collect, publish, sync
from bingduoduo.config import load_config, load_json, save_json
from bingduoduo.evaluation import evaluate, matches
from bingduoduo.extract import BudgetExceeded, Engine
from bingduoduo.sections import resolve_section_ranges, table_pages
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

    def test_refresh_selected_sections_only(self) -> None:
        cfg = load_config()
        selected, other = cfg.companies[:2]
        reports = [dict(code=c.code, year=cfg.last_year, announcement_id=c.code,
                        disclosure_date="2026-01-01", sha256="旧索引同一哈希")
                   for c in (selected, other)]
        index = [dict(row, chunks=1) for row in reports]
        save_json(self.root / "companies.json", {"last_year": cfg.last_year})

        def locate(rows: list[dict], output: Path) -> int:
            save_json(output, [dict(rows[0], chunks=3)])
            return 0

        with patch.object(sync, "CACHE_DIR", self.root), \
                patch.object(sync, "SECTIONS_INDEX_PATH", self.root / "companies.json"), \
                patch.object(sync, "load_sections_index", return_value=index), \
                patch.object(sync, "load_manifest", return_value={"reports": reports}), \
                patch.object(sync, "discover_reports", return_value=[]), \
                patch.object(sync, "cache_report", side_effect=lambda row: row), \
                patch.object(sync, "run_sections", side_effect=locate) as run:
            for _ in range(2):
                failures = {}
                sync._scan(cfg, (selected,), self.root, failures)
                self.assertFalse(failures)
                result = load_json(self.root / "sections.json")
                self.assertEqual({r["code"]: r["chunks"] for r in result}, {selected.code: 3, other.code: 1})
            run.assert_called_once_with([reports[0]], self.root / "changes.json")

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

    def test_nested_plan_boundaries(self) -> None:
        for title, child, stop in [
            ("3. 2022年经营计划", "I) 整体经营基调", "4. 风险和应对"),
            ("2、公司经营目标", "1）持续提升经营管理效率", "3、公司面临的风险和应对措施"),
            ("1. 经营计划", "(1) 产品策略", "2、其他"),
            ("（1）经营计划", "I）业务经营", "(2) 风险"),
            ("经营计划", "1、产品策略", "其他"),
            ("2026年经营计划", "标准产品业务策略", "风险和应对"),
            ("经营计划", "（1）网络建设", "（四）风险"),
        ]:
            with self.subTest(title=title, stop=stop):
                rows = ["十一、公司未来发展的展望", title, child, "具体如下：", "3.070 亿吨",
                        "第三节 管理层讨论与分析", "跨页正文。", stop, "后续内容。"]
                tracks = resolve_section_ranges([
                    (1 if i < 5 else 2, line, [0, 50]) for i, line in enumerate(rows)
                ])
                self.assertEqual([i for i in sorted(tracks) if tracks[i] == (1, "plan")],
                                 list(range(1, 7)))

    def test_indicator_row_units_and_columns(self) -> None:
        for unit in ("亿吨", "万吨", "亿元", "万元", "元", "万套", "GW", "%", "亿千瓦时"):
            with self.subTest(unit=unit):
                row = f"指标\t{unit} 1,234.50 200 (3.0)"
                self.assertTrue(matches(row, Decimal("1234.5"), unit))
                for wrong in ("234.5", "1234", "200", "3", "-3", "1234.50200"):
                    self.assertFalse(matches(row, Decimal(wrong), unit))
        self.assertTrue(matches("增幅 ％ (2.5) 3", Decimal("-2.5"), "%"))
        for row in ("收入 亿元 20", "收入 万元 20", "收入 元\n20", "收入 元 2,0",
                    "收入 元 10；成本 元 20", "收入 元 10 20%", "收入 元 (20)"):
            self.assertFalse(matches(row, Decimal(20), "元"))

    def test_indicator_evaluation_rejects_wrong_metric_and_prior_period(self) -> None:
        rule = dict(kind="scale", operator=">=", target_value=2.978, actual_value=3.134,
                    unit="亿吨", is_approx=False, is_expired=True)
        item = dict(metric="商品煤产量", target="2.978亿吨", actual="3.134亿吨", evaluation=rule,
                    plan_quote="商品煤产量 亿吨 2.978 3.070 (3.0)",
                    result_quote="商品煤产量 亿吨 3.134 2.978 105.2 3.070 2.1")
        self.assertEqual(evaluate(item)["difference"], 0.156)
        for change in [
            dict(metric="煤炭销售量"),
            dict(result_quote="煤炭销售量 亿吨 3.134 2.978 105.2"),
            dict(actual="2.978亿吨", evaluation=dict(rule, actual_value=2.978)),
            dict(target="3.070亿吨", evaluation=dict(rule, target_value=3.070)),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate(dict(item, **change))

    @patch("bingduoduo.verify.fitz.open")
    def test_scoped_pdf_close(self, opened: Mock) -> None:
        with self.assertRaises(ValueError), company_documents() as get_doc:
            self.assertIs(get_doc("1"), get_doc("1"))
            raise ValueError("中止核验")
        opened.return_value.close.assert_called_once()

    def test_verify_cached_doc_reads_each_page_once_and_preserves_checks(self) -> None:
        from bingduoduo.verify import _CachedDoc, verify_quote_in_pdf

        calls = {"page1": 0, "page2": 0}

        class FakePage:
            def __init__(self, key: str, text: str) -> None:
                self.key = key
                self.text = text

            def get_text(self) -> str:
                calls[self.key] += 1
                return self.text

        class FakeDoc:
            def __init__(self) -> None:
                self.pages = [
                    FakePage("page1", "2024 年计划实现 营业收入 100 亿元，净利润 20 亿元。"),
                    FakePage("page2", "第二页 实绩完成 105 亿元。"),
                ]

            def __len__(self) -> int:
                return len(self.pages)

            def __getitem__(self, idx: int) -> FakePage:
                return self.pages[idx]

        cached = _CachedDoc(FakeDoc())  # type: ignore[arg-type]
        for quote in ("营业收入100亿元", "净利润20亿元", "2024年计划实现营业收入100亿元"):
            verify_quote_in_pdf(cached, 1, quote, "缓存命中测试")
        self.assertEqual(calls, {"page1": 1, "page2": 0})
        verify_quote_in_pdf(cached, 2, "实绩完成105亿元", "第二页测试")
        self.assertEqual(calls, {"page1": 1, "page2": 1})
        with self.assertRaisesRegex(ValueError, "未命中原句"):
            verify_quote_in_pdf(cached, 1, "不存在的指标999亿元", "失配测试")
        with self.assertRaisesRegex(ValueError, "页码越界"):
            verify_quote_in_pdf(cached, 3, "越界", "越界测试")
        self.assertEqual(calls, {"page1": 1, "page2": 1})
