"""M3 第二阶段：故障注入与跨行业边界单元测试。

全部用例在临时目录中运行，使用假时钟、合成 PDF、Mock 响应与临时路径，
不访问公网、不调用真实模型接口、不写入正式目录。
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import threading
import unittest
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from dataclasses import asdict
from email.utils import formatdate
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import fitz
import requests
from jsonschema import ValidationError

from bingduoduo import cli, collect, extract, publish, sections, sync, verify
from bingduoduo.classifications import digest
from bingduoduo.config import (
    CompanyConfig,
    ProjectConfig,
    compute_sha256,
    load_config,
    load_json,
    normalize_text,
    save_json,
)
from bingduoduo.extract import BudgetExceeded, Engine, _empty_reason
from bingduoduo.schemas import validate_plan_file


def api_response(data: dict[str, Any], prompt_tokens: int = 100, completion_tokens: int = 50) -> Mock:
    """构造模拟的 DeepSeek chat/completions 响应。"""
    result = Mock(status_code=200)
    result.json.return_value = {
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        "choices": [{"message": {"content": json.dumps(data, ensure_ascii=False)}}],
    }
    return result


def write_pdf(path: Path, pages: list[Any], toc: list[list[Any]] | None = None) -> Path:
    """生成合成 PDF；每一页按行写入中文文本，可附加书签目录。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for lines in pages:
        if isinstance(lines, str):
            lines = [lines]
        page = doc.new_page()
        y = 72
        for line in lines:
            page.insert_text((72, y), line, fontname="china-s", fontsize=11)
            y += 18
    if toc:
        doc.set_toc(toc)
    doc.save(str(path))
    doc.close()
    return path


def make_download_pdf(year: int = 2025, code: str = "000001",
                      company: str = "测试公司", pages: int = 10) -> bytes:
    """生成可通过 cache_report 封面与页数校验的合成 PDF 字节。"""
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        if i == 0:
            page.insert_text((72, 72), f"{code} {company}", fontname="china-s", fontsize=12)
            page.insert_text((72, 102), f"{year}年年度报告", fontname="china-s", fontsize=12)
        else:
            page.insert_text((72, 72), "附注", fontname="china-s", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


class FakeStreamResponse:
    """模拟 requests stream 响应，支持迭代内容与并发回调。"""

    def __init__(self, chunks: list[bytes], on_iter=None, on_exit=None) -> None:
        self.chunks = chunks
        self.on_iter = on_iter
        self.on_exit = on_exit

    def __enter__(self) -> "FakeStreamResponse":
        return self

    def __exit__(self, *exc: Any) -> bool:
        if self.on_exit:
            self.on_exit()
        return False

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, size: int = 131072):
        if self.on_iter:
            self.on_iter()
        for chunk in self.chunks:
            yield chunk


class FakePage:
    def __init__(self, text: str) -> None:
        self.text = text

    def get_text(self, *args: Any, **kwargs: Any) -> str:
        return self.text


class FakeDoc:
    """供 extract._evidence 使用的轻量文档。"""

    def __init__(self, pages: list[str]) -> None:
        self.pages = [FakePage(text) for text in pages]

    def __len__(self) -> int:
        return len(self.pages)

    def __getitem__(self, index: int) -> FakePage:
        return self.pages[index]


def tree_state(paths: list[Path]) -> dict[str, Any]:
    """记录文件/目录字节摘要；目录记录相对路径到文件哈希的映射。"""
    state: dict[str, Any] = {}
    for path in paths:
        path = Path(path)
        if path.is_file():
            state[str(path)] = compute_sha256(path)
        elif path.is_dir():
            state[str(path)] = {
                item.relative_to(path).as_posix(): compute_sha256(item)
                for item in sorted(path.rglob("*")) if item.is_file()
            }
        else:
            state[str(path)] = None
    return state


@contextmanager
def publish_sandbox(root: Path, **options: Any):
    """在临时目录中搭建 _publish 沙盒，所有同步全局路径均指向临时目标。"""
    root = Path(root)
    project = root / "project"
    stage = root / "stage"
    cache = root / "cache"
    targets = root / "targets"
    for directory in (
        project / "web/src", project / "web/node_modules",
        project / "web/dist/data", project / "src/bingduoduo",
        stage / "plans", stage / "ledgers",
        targets / "plans", targets / "ledgers", targets / "webdata", cache,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "package.json", "tsconfig.json", "vite.config.ts", "build-offline.mjs"):
        (project / "web" / name).write_text("template", encoding="utf-8")
    (project / "web/src/main.ts").write_text("// src", encoding="utf-8")
    (project / "src/bingduoduo/__init__.py").write_text("", encoding="utf-8")

    t_config = targets / "companies.json"
    t_config.write_text('{"old":"config"}\n', encoding="utf-8")
    t_manifest = targets / "reports.json"
    t_manifest.write_text('{"old":"reports"}\n', encoding="utf-8")
    t_index = targets / "sections.json"
    t_index.write_text('{"old":"sections"}\n', encoding="utf-8")
    t_plans = targets / "plans"
    (t_plans / "old.json").write_text('{"old":"plan"}\n', encoding="utf-8")
    t_ledgers = targets / "ledgers"
    (t_ledgers / "old.json").write_text('{"old":"ledger"}\n', encoding="utf-8")
    t_webdata = targets / "webdata"
    (t_webdata / "manifest.json").write_text('{"old":"web"}\n', encoding="utf-8")
    t_webdist = project / "web/dist"
    (t_webdist / "index.html").write_text("old dist", encoding="utf-8")
    t_html = project / "饼多多.html"
    t_html.write_text("old html", encoding="utf-8")
    t_state = cache / "extract_state.json"
    if options.get("extract_state_exists", False):
        t_state.write_text('{"old":"state"}\n', encoding="utf-8")

    (stage / "companies.json").write_text('{"new":"config"}\n', encoding="utf-8")
    (stage / "reports.json").write_text('{"new":"reports"}\n', encoding="utf-8")
    (stage / "sections.json").write_text('{"new":"sections"}\n', encoding="utf-8")
    (stage / "plans/new.json").write_text('{"new":"plan"}\n', encoding="utf-8")
    (stage / "ledgers/new.json").write_text('{"new":"ledger"}\n', encoding="utf-8")
    engine = SimpleNamespace(state={"version": "new"}, plans=stage / "plans", ledgers=stage / "ledgers")
    target_paths = [
        t_config, t_manifest, t_index, t_plans, t_ledgers,
        t_webdata, t_webdist, t_html, t_state,
    ]
    original_state = tree_state(target_paths)

    files = options.get("files")
    if files is None:
        files = {"manifest.json": {"v": "new"}}
    dist_values = options.get("dist_values")
    if dist_values is None:
        dist_values = files
    bundle_value = options.get("bundle_value")
    if bundle_value is None:
        bundle_value = files
    assemble_error = options.get("assemble_error")
    write_error = options.get("write_error")
    build_error = options.get("build_error")
    build_noop = options.get("build_noop", False)
    real_commit = options.get("real_commit", False)
    fault_at = options.get("exchange_fault_at")
    subprocess_calls: list[list[str]] = []
    commit_calls: list[Any] = []
    exchange_calls: list[Any] = []
    exchange_faulted = [False]
    journal = cache / "publish.json"

    def fake_write_shards(output: Path, written_files: dict[str, Any]) -> None:
        if write_error is not None:
            raise write_error
        output = Path(output)
        output.mkdir(parents=True, exist_ok=True)
        for name, value in written_files.items():
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def fake_run(command: list[str], cwd: Any = None, check: Any = None, env: Any = None) -> None:
        subprocess_calls.append(list(command))
        if build_error is not None:
            raise build_error
        if build_noop:
            return None
        web_dir = Path(cwd)
        dist = web_dir / "dist"
        dist.mkdir(parents=True, exist_ok=True)
        (dist / "index.html").write_text("new dist", encoding="utf-8")
        for name, value in dist_values.items():
            target = dist / "data" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        (stage / "饼多多.html").write_text("new html", encoding="utf-8")

    real_commit_fn = publish.commit_paths

    def commit_spy(pairs: list[tuple[Path, Path]], journal_path: Path) -> Any:
        commit_calls.append((list(pairs), Path(journal_path)))
        if real_commit:
            return real_commit_fn(pairs, journal_path)
        return None

    stack = ExitStack()
    try:
        for attribute, value in (
            ("ROOT", project), ("CONFIG_PATH", t_config), ("MANIFEST_PATH", t_manifest),
            ("SECTIONS_INDEX_PATH", t_index), ("CURATED_PLANS_DIR", t_plans),
            ("CURATED_LEDGERS_DIR", t_ledgers), ("WEB_DATA_PATH", t_webdata),
            ("CACHE_DIR", cache),
        ):
            stack.enter_context(patch.object(sync, attribute, value))
        stack.enter_context(patch.object(
            sync, "run_verify", Mock(return_value=options.get("verify_code", 0))
        ))
        assemble_mock = (
            Mock(side_effect=assemble_error) if assemble_error is not None
            else Mock(return_value={})
        )
        stack.enter_context(patch.object(sync, "assemble_site_data", assemble_mock))
        stack.enter_context(patch.object(sync, "shards", Mock(return_value=files)))
        stack.enter_context(patch.object(sync, "write_shards", Mock(side_effect=fake_write_shards)))
        stack.enter_context(patch.object(sync, "bundle", Mock(return_value=bundle_value)))
        stack.enter_context(patch.object(sync.subprocess, "run", Mock(side_effect=fake_run)))
        stack.enter_context(patch.object(sync, "commit_paths", commit_spy))
        if fault_at is not None:
            real_exchange = publish._exchange

            def exchange_spy(source: Path, target: Path) -> None:
                exchange_calls.append((Path(source), Path(target)))
                if len(exchange_calls) == fault_at:
                    exchange_faulted[0] = True
                    raise OSError(f"注入交换故障 #{fault_at}")
                return real_exchange(source, target)

            stack.enter_context(patch.object(publish, "_exchange", exchange_spy))
        env = SimpleNamespace(
            project=project, stage=stage, cache=cache, targets=targets, journal=journal,
            engine=engine, target_paths=target_paths, original_state=original_state,
            target_state=lambda: tree_state(target_paths),
            commit_calls=commit_calls, subprocess_calls=subprocess_calls,
            exchange_calls=exchange_calls, exchange_faulted=exchange_faulted,
            files=files,
        )
        yield env
    finally:
        stack.close()


class CollectFaultInjectionTests(unittest.TestCase):
    """矩阵 1：采集限速、退避与防呆。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.company = CompanyConfig("000001", "测试公司", "org1", "szse", "A股", "2023-06-01")
        self.cfg = ProjectConfig(2021, 2025, "2026-01-01", (self.company,))

    def announcement(self, announcement_id: str = "123456", year: int = 2024,
                     title: str | None = None, **overrides: Any) -> dict[str, Any]:
        row = {
            "announcementId": announcement_id,
            "announcementTitle": title or f"{self.company.name}：{year}年年度报告",
            "secCode": self.company.code,
            "orgId": self.company.org_id,
            "adjunctUrl": f"finalpage/2025-03-01/{announcement_id}.PDF",
            "announcementTime": 1740758400000,
        }
        row.update(overrides)
        return row

    def test_rate_limiter_and_global_limiters(self) -> None:
        now = [0.0]
        sleeps: list[float] = []

        def sleep(delay: float) -> None:
            sleeps.append(round(delay, 6))
            now[0] += delay

        limiter = collect.RateLimiter(2.5, clock=lambda: now[0], sleep=sleep)
        limiter.wait()
        limiter.wait()
        limiter.wait()
        self.assertEqual(sleeps, [2.5, 2.5])
        self.assertEqual(now[0], 5.0)
        now[0] += 10
        limiter.wait()
        self.assertEqual(sleeps, [2.5, 2.5])
        self.assertIsInstance(collect.QUERY_LIMIT, collect.RateLimiter)
        self.assertIsInstance(collect.PDF_LIMIT, collect.RateLimiter)
        self.assertIsNot(collect.QUERY_LIMIT, collect.PDF_LIMIT)
        self.assertIsInstance(collect.DOWNLOAD_SLOTS, threading.BoundedSemaphore)

    def test_retry_transient_backoff_retry_after_and_permanent_errors(self) -> None:
        now = 1_800_000_000.0

        def http_error(status: int, headers: dict[str, str] | None = None) -> requests.HTTPError:
            response = requests.Response()
            response.status_code = status
            if headers:
                response.headers.update(headers)
            return requests.HTTPError(response=response)

        cases = [
            (408, None, [max(0.0, 1 * 1.0), max(0.0, 2 * 1.0)]),
            (503, None, [1.0, 2.0]),
        ]
        for status, headers, expected in cases:
            with self.subTest(status=status):
                sleep = Mock()
                fn = Mock(side_effect=[http_error(status), http_error(status), "ok"])
                self.assertEqual(
                    collect._retry(fn, sleep=sleep, jitter=lambda: 0.0, now=lambda: now),
                    "ok",
                )
                self.assertEqual([c.args for c in sleep.call_args_list], [(expected[0],), (expected[1],)])
                self.assertEqual(fn.call_count, 3)

        # 429 秒数 Retry-After 与指数退避取较大值，抖动参与退避上界。
        sleep = Mock()
        fn = Mock(side_effect=[
            http_error(429, {"Retry-After": "6"}),
            http_error(429, {"Retry-After": "1"}),
            "ok",
        ])
        self.assertEqual(
            collect._retry(fn, sleep=sleep, jitter=lambda: 0.5, now=lambda: now), "ok"
        )
        self.assertEqual([c.args for c in sleep.call_args_list], [(6.0,), (3.0,)])

        # HTTP 日期格式 Retry-After。
        sleep = Mock()
        date_header = formatdate(now + 7, usegmt=True)
        fn = Mock(side_effect=[http_error(429, {"Retry-After": date_header}), "ok"])
        self.assertEqual(
            collect._retry(fn, sleep=sleep, jitter=lambda: 0.0, now=lambda: now), "ok"
        )
        self.assertEqual(sleep.call_count, 1)
        self.assertAlmostEqual(sleep.call_args_list[0].args[0], 7.0, places=6)

        # 连接、超时、分块传输或 TLS 临时断连均重试。
        transient = [
            requests.ConnectionError("连接被重置"),
            requests.Timeout("读取超时"),
            requests.exceptions.ChunkedEncodingError("分块中断"),
            requests.exceptions.SSLError("EOF occurred in violation of protocol"),
        ]
        for exc in transient:
            with self.subTest(transient=type(exc).__name__):
                sleep = Mock()
                fn = Mock(side_effect=[exc, "ok"])
                self.assertEqual(
                    collect._retry(fn, sleep=sleep, jitter=lambda: 0.0, now=lambda: now), "ok"
                )
                self.assertEqual([c.args for c in sleep.call_args_list], [(1.0,)])
                self.assertEqual(fn.call_count, 2)

        # 永久错误立即失败，不重试。
        for exc in (
            http_error(400), http_error(403), http_error(404),
            requests.exceptions.SSLError("certificate verify failed"),
            requests.exceptions.InvalidURL("bad url"),
            ValueError("业务校验失败"),
        ):
            with self.subTest(permanent=type(exc).__name__):
                sleep = Mock()
                fn = Mock(side_effect=exc)
                with self.assertRaises(type(exc)):
                    collect._retry(fn, sleep=sleep, jitter=lambda: 0.0, now=lambda: now)
                fn.assert_called_once()
                sleep.assert_not_called()

        # 重试耗尽抛出最后一次异常，最多三次调用。
        sleep = Mock()
        fn = Mock(side_effect=[requests.Timeout("1"), requests.Timeout("2"), requests.Timeout("3")])
        with self.assertRaises(requests.Timeout):
            collect._retry(fn, sleep=sleep, jitter=lambda: 0.0, now=lambda: now)
        self.assertEqual(fn.call_count, 3)
        self.assertEqual([c.args for c in sleep.call_args_list], [(1.0,), (2.0,)])

    def test_discover_empty_page_pagination_stall_and_dedup(self) -> None:
        with patch.object(collect, "QUERY_LIMIT") as limiter, \
                patch.object(collect.requests, "post") as post:
            # 真正的零公告响应正常返回空列表。
            post.return_value.json.return_value = {
                "hasMore": False, "announcements": [], "totalAnnouncement": 0,
            }
            self.assertEqual(collect.discover_reports(self.company, self.cfg), [])
            self.assertEqual(limiter.wait.call_count, 1)

            # 空 200 响应不能被误判为正常结束。
            for payload in (
                {"hasMore": True, "announcements": [], "totalAnnouncement": 0},
                {"hasMore": False, "announcements": [], "totalAnnouncement": 3},
            ):
                post.return_value.json.return_value = payload
                with self.assertRaisesRegex(ValueError, "空数据"):
                    collect.discover_reports(self.company, self.cfg)

            # 非首页空列表按原页码限速重试，耗尽后仍须报错。
            post.reset_mock()
            first = {"hasMore": True, "announcements": [self.announcement()], "totalAnnouncement": 2}
            empty = {"hasMore": False, "announcements": [], "totalAnnouncement": 2}
            post.return_value.json.side_effect = [first, empty, empty, empty]
            sleep = Mock()
            retry = collect._retry
            with patch.object(collect, "_retry", lambda fn: retry(fn, sleep=sleep, jitter=lambda: 0.5)):
                with self.assertRaisesRegex(ValueError, "第 2 页返回空数据"):
                    collect.discover_reports(self.company, self.cfg)
                self.assertEqual([c.kwargs["data"]["pageNum"] for c in post.call_args_list], [1, 2, 2, 2])
                self.assertEqual([c.args for c in sleep.call_args_list], [(1.5,), (3.0,)])
                limiter.reset_mock()
                post.return_value.json.side_effect = [
                    first, empty, {**empty, "announcements": None},
                    {**empty, "announcements": [self.announcement("2", 2023)]},
                ]
                rows = collect.discover_reports(self.company, self.cfg)
                self.assertEqual([r["year"] for r in rows], [2024, 2023])
                self.assertEqual(limiter.wait.call_count, 4)

            # 格式异常。
            for payload in ({}, {"hasMore": True, "announcements": "bad"}):
                post.return_value.json.side_effect = None
                post.return_value.json.return_value = payload
                with self.assertRaisesRegex(ValueError, "格式异常|公告列表格式异常"):
                    collect.discover_reports(self.company, self.cfg)

            # 重复页/停滞页防死循环。
            post.return_value.json.side_effect = [
                {"hasMore": True, "announcements": [self.announcement("1")], "totalAnnouncement": 2},
                {"hasMore": True, "announcements": [self.announcement("1")], "totalAnnouncement": 2},
            ]
            with self.assertRaisesRegex(ValueError, "重复或停滞"):
                collect.discover_reports(self.company, self.cfg)

            # 超过 max_pages 上限防死循环。
            post.reset_mock()
            post.return_value.json.side_effect = [
                {"hasMore": True, "announcements": [self.announcement("1")], "totalAnnouncement": 9},
                {"hasMore": True, "announcements": [self.announcement("2", 2023)], "totalAnnouncement": 9},
            ]
            with self.assertRaisesRegex(ValueError, "超过分页上限"):
                collect.discover_reports(self.company, self.cfg, max_pages=2)
            self.assertEqual(post.call_count, 2)

            # 跨页部分重叠 ID 去重。
            post.return_value.json.side_effect = [
                {"hasMore": True, "announcements": [
                    self.announcement("1", 2024), self.announcement("2", 2023),
                ], "totalAnnouncement": 3},
                {"hasMore": False, "announcements": [
                    self.announcement("2", 2023), self.announcement("3", 2023),
                ], "totalAnnouncement": 3},
            ]
            rows = collect.discover_reports(self.company, self.cfg)
            self.assertEqual([r["announcement_id"] for r in rows], ["1", "2", "3"])

            # 重复公告 ID 元数据冲突。
            post.return_value.json.side_effect = [
                {"hasMore": True, "announcements": [self.announcement("1", 2024)], "totalAnnouncement": 2},
                {"hasMore": False, "announcements": [
                    self.announcement("1", 2023), self.announcement("2", 2023),
                ], "totalAnnouncement": 2},
            ]
            with self.assertRaisesRegex(ValueError, "元数据冲突"):
                collect.discover_reports(self.company, self.cfg)

    def test_discover_records_filtering_and_validation(self) -> None:
        good_item = self.announcement("123456", 2024, title="<em>测试公司：2024年年度报告</em>")
        mismatched = [
            self.announcement("200001", 2022),  # 上市前年份
            self.announcement("200002", 2020),  # 配置范围之外
            self.announcement("200003", 2024, secCode="600000"),
            self.announcement("200004", 2024, orgId="other"),
            self.announcement("200005", 2024, title="2024年半年度报告"),
        ]
        payload = {"hasMore": False, "totalAnnouncement": 6, "announcements": [*mismatched, good_item]}
        with patch.object(collect, "QUERY_LIMIT"), \
                patch.object(collect.requests, "post") as post:
            post.return_value.json.return_value = payload
            rows = collect.discover_reports(self.company, self.cfg)
            self.assertEqual(len(rows), 1)
            record = rows[0]
            self.assertEqual(record["year"], 2024)
            self.assertEqual(record["title"], "测试公司：2024年年度报告")
            self.assertEqual(record["disclosure_date"], "2025-03-01")
            self.assertEqual(record["url"], "https://static.cninfo.com.cn/finalpage/2025-03-01/123456.PDF")
            call = post.call_args
            self.assertNotIn("verify", call.kwargs)
            self.assertTrue(call.kwargs["data"]["stock"].startswith(self.company.code))

            # 异常 PDF 路径格式与公告 ID 格式拒绝。
            for bad_item, message in (
                (self.announcement("123456", 2024, adjunctUrl="evil/123.pdf"), "异常 PDF 路径格式"),
                (self.announcement("abc", 2024, adjunctUrl="finalpage/2025-03-01/999.PDF"),
                 "公告 ID 格式异常"),
            ):
                post.return_value.json.return_value = {
                    "hasMore": False, "totalAnnouncement": 1, "announcements": [bad_item],
                }
                with self.assertRaisesRegex(ValueError, message):
                    collect.discover_reports(self.company, self.cfg)

    def test_typo_is_not_a_loose_title_search(self) -> None:
        annual = "测试公司股份有限公司2024年年报报告"
        titles = [annual, annual + "摘要", annual + "（英文版）", annual + "更正公告",
                  "取消" + annual, "2024年半年度报告", "2024年季度报告", "2024年审计报告"]
        with patch.object(collect, "_announcements", return_value=[
            self.announcement(str(i), title=title) for i, title in enumerate(titles)
        ]):
            rows = collect.discover_reports(self.company, self.cfg)
        self.assertEqual([(r["year"], r["title"]) for r in rows], [(2024, annual)])
        for cover in ("2023年年度报告", "2024年年度报告摘要", "2024年年度报告（英文版）"):
            with fitz.open(write_pdf(self.root / cover, [["测试公司", cover]] + ["正文"] * 11)) as doc:
                with self.assertRaises(collect.IdentityError):
                    collect._check_identity(doc, rows[0])

    def test_same_title_fallback_respects_locks_and_failure_types(self) -> None:
        full = dict(code=self.company.code, company=self.company.name, year=2024, title="2024年年度报告",
                    announcement_id="1", disclosure_date="2025-03-01", sha256="全文")
        rejected = dict(full, announcement_id="3", identity_rejected=True, error="摘要")
        duplicate = dict(full, announcement_id="2")
        revised = dict(full, announcement_id="4", sha256="修订", disclosure_date="2025-04-01")
        self.assertEqual(collect.select_reports([rejected, full, duplicate, revised], {"1"}), [full, revised])
        self.assertEqual(collect.select_reports([rejected], set()), [rejected])
        self.assertIn(rejected, collect.select_reports([rejected, full], {"3"}))
        conflict = dict(duplicate, error="锁定哈希不一致")
        self.assertIn(conflict, collect.select_reports([conflict, full], set()))

        save_json(self.root / "companies.json", {"last_year": self.cfg.last_year})
        with patch.object(sync, "CACHE_DIR", self.root), \
                patch.object(sync, "load_manifest", return_value={"reports": []}), \
                patch.object(sync, "discover_reports", return_value=[rejected, full]), \
                patch.object(sync, "cache_report", side_effect=lambda row: row) as cache, \
                patch.object(sync, "run_sections", side_effect=lambda rows, path: save_json(path, rows)):
            failures = {}
            self.assertEqual(sync._scan(self.cfg, (self.company,), self.root, failures), [full])
            self.assertFalse(failures)
            self.assertEqual([call.args[0]["announcement_id"] for call in cache.call_args_list], ["3", "1"])

    def test_corrupt_text_needs_bound_review_and_blocks_both_ledgers(self) -> None:
        row = dict(code=self.company.code, company=self.company.name, year=2024, title="2024年年度报告",
                   announcement_id="1", url="模拟原件")
        pages = ["乱码"] * 10
        pages[6] = "测试公司2024 年年度报告"
        pages[9] = "测试公司股份有限公司 已审财务报表 2022年度"
        pdf = write_pdf(self.root / "1.pdf", pages)
        sha = compute_sha256(pdf)
        review = dict(code=row["code"], company=row["company"], year=2024, announcement_ids=["1"],
                      cover_page=1, cover="测试公司股份有限公司 2024年年度报告 000001", issuer="测试公司股份有限公司",
                      pages=10, header_page=7, statement_page=10)
        save_json(pdf.with_suffix(".json"), dict(row, sha256=sha))
        with patch.object(collect, "pdf_path_for", return_value=pdf), \
                patch.dict(collect.IDENTITY_REVIEWS, {}, clear=True):
            self.assertIn("error", collect.cache_report(row))
            collect.IDENTITY_REVIEWS[sha] = review
            self.assertIn("佐证", collect.cache_report(row)["error"])
            pages[9] = pages[9].replace("2022", "2024")
            write_pdf(pdf, pages)
            sha = compute_sha256(pdf)
            save_json(pdf.with_suffix(".json"), dict(row, sha256=sha))
            self.assertIn("error", collect.cache_report(row))
            collect.IDENTITY_REVIEWS[sha] = review
            self.assertIn("error", collect.cache_report(dict(row, code="000002")))
            reviewed = collect.cache_report(row)
            self.assertEqual(reviewed["text_issue"], collect.TEXT_ISSUE)
        engine = SimpleNamespace(isolated=0, reasons={})
        before, after = dict(row, year=2023, announcement_id="2"), dict(row, year=2025, announcement_id="3")
        with patch.object(sync, "extract_plans_for_company", return_value=[]) as plans, \
                patch.object(sync, "extract_ledger_for_company_year") as ledger:
            sync._process(engine, self.company, [before, reviewed, after])
            plans.assert_called_once_with(engine, self.company, [before, after])
            ledger.assert_not_called()
        for year in (2024, 2025):
            self.assertIn("编码异常", engine.reasons[row["code"], year, "ledger"])

    def test_short_annual_title_and_supplement(self) -> None:
        invalid = ["年报摘要", "年报英文版", "半年报", "季报", "年报更正", "取消年报", "审计报告"]
        first = [self.announcement(str(i), title="测试公司" + t) for i, t in enumerate(invalid)]
        annual = self.announcement("88", title="测试公司年报")
        late = self.announcement("89", title="测试公司年报", announcementTime=1751328000000)
        with patch.object(collect, "QUERY_LIMIT"), patch.object(collect.requests, "post") as post:
            post.return_value.json.side_effect = [
                dict(hasMore=False, announcements=first),
                dict(hasMore=False, announcements=[annual, late, self.announcement("90", title="其他公司年报")]),
            ]
            rows = collect.discover_reports(self.company, self.cfg)
            self.assertEqual([(r["year"], r["announcement_id"]) for r in rows], [(2024, "88")])
            self.assertEqual([c.kwargs["data"]["searchkey"] for c in post.call_args_list], ["年度报告", "年报"])

    def test_identity_checks_year_and_profile_on_same_page(self) -> None:
        row = dict(year=2024, company="测试公司", code="000001", title="测试公司年报")
        for year, profile, valid in [
            ("2024 年年度报告", "股票简称 测试公司 股票代码 000001", True),
            ("2023 年年度报告", "测试公司 000001", False),
            ("2024", "测试公司 000001", False),
            ("2024 年年度报告", "其他公司 000001", False),
            ("2024 年年度报告", "测试公司 000002", False),
        ]:
            with self.subTest(year=year, profile=profile):
                path = write_pdf(self.root / "身份.pdf", [
                    ["法定全称股份有限公司", year], "2024 年财务比较数据", *(["释义"] * 8), profile,
                ])
                with fitz.open(path) as doc:
                    if valid:
                        self.assertEqual(collect._check_identity(doc, row), 11)
                        self.assertEqual(collect._check_identity(doc, dict(row, title="2024年年度报告")), 11)
                    else:
                        with self.assertRaisesRegex(ValueError, "报告年份异常"):
                            collect._check_identity(doc, row)

    def test_cache_report_rejects_bad_content_and_hash_conflicts(self) -> None:
        pdf_dir = self.root / "pdf"
        pdf_dir.mkdir()
        row = {
            "code": "000001", "company": "测试公司", "year": 2025,
            "title": "测试公司：2025年年度报告", "announcement_id": "500001",
            "disclosure_date": "2026-03-01",
            "url": "https://static.cninfo.com.cn/finalpage/2026-03-01/500001.PDF",
        }
        valid_bytes = make_download_pdf(2025, "000001", "测试公司", 10)
        valid_sha = __import__("hashlib").sha256(valid_bytes).hexdigest()
        with patch.object(collect, "pdf_path_for", side_effect=lambda rid: pdf_dir / f"{rid}.pdf"), \
                patch.object(collect, "PDF_LIMIT") as pdf_limiter, \
                patch.object(collect.requests, "get") as get:
            # 非 PDF 内容拒绝。
            get.return_value = FakeStreamResponse([b"not a pdf"])
            result = collect.cache_report(dict(row))
            self.assertIn("不是有效 PDF", result["error"])
            self.assertFalse((pdf_dir / "500001.pdf").exists())
            self.assertNotIn("verify", get.call_args.kwargs)

            # 损坏的 PDF 内容拒绝。
            get.return_value = FakeStreamResponse([b"%PDF-1.7\nbroken"])
            result = collect.cache_report(dict(row))
            self.assertIn("error", result)
            self.assertFalse((pdf_dir / "500001.pdf").exists())

            # 页数不足或封面身份异常拒绝。
            short_pdf = make_download_pdf(2025, "000001", "测试公司", 3)
            wrong_company = make_download_pdf(2025, "600000", "其他公司", 10)
            wrong_year = make_download_pdf(2020, "000001", "测试公司", 10)
            for content, label in ((short_pdf, "短文件"), (wrong_company, "错公司"),
                                   (wrong_year, "错年份")):
                with self.subTest(label=label):
                    get.return_value = FakeStreamResponse([content])
                    result = collect.cache_report(dict(row))
                    self.assertIn("封面公司身份或报告年份异常", result["error"])
                    self.assertFalse((pdf_dir / "500001.pdf").exists())

            # 正常下载并写入 PDF 与旁车元数据；再次调用直接复用缓存。
            get.reset_mock()
            waits_before = pdf_limiter.wait.call_count
            get.return_value = FakeStreamResponse([valid_bytes[:100], valid_bytes[100:]])
            ok = collect.cache_report({**row, "sha256": valid_sha})
            self.assertNotIn("error", ok)
            self.assertEqual((ok["pages"], ok["sha256"]), (10, valid_sha))
            self.assertEqual((pdf_dir / "500001.pdf").read_bytes(), valid_bytes)
            sidecar = pdf_dir / "500001.json"
            saved = load_json(sidecar)
            self.assertEqual((saved["sha256"], saved["pages"], saved["url"]),
                             (valid_sha, 10, row["url"]))
            self.assertEqual(get.call_count, 1)
            self.assertNotIn("verify", get.call_args.kwargs)
            cached = collect.cache_report({**row, "sha256": valid_sha})
            self.assertEqual(cached["sha256"], valid_sha)
            self.assertEqual(get.call_count, 1)
            self.assertEqual(pdf_limiter.wait.call_count, waits_before + 1)
            mismatch = collect.cache_report({**row, "year": 2024, "title": "测试公司年报"})
            self.assertIn("报告年份异常", mismatch["error"])
            self.assertEqual(get.call_count, 1)

            # 锁定 SHA-256 与旁车哈希冲突时拒绝覆盖。
            before = (pdf_dir / "500001.pdf").read_bytes()
            conflict = collect.cache_report({**row, "sha256": "0" * 64})
            self.assertIn("锁定 SHA-256 冲突", conflict["error"])
            self.assertEqual((pdf_dir / "500001.pdf").read_bytes(), before)
            self.assertEqual(get.call_count, 1)

            # 旁车与已有文件哈希突变、下载内容又不匹配锁定哈希时拒绝覆盖并报错。
            mutated_row = dict(row, announcement_id="500002", sha256=valid_sha)
            mutated_path = pdf_dir / "500002.pdf"
            old_bytes = b"%PDF-1.7\nold-content"
            mutated_path.write_bytes(old_bytes)
            save_json(pdf_dir / "500002.json", {
                "sha256": valid_sha, "url": row["url"], "pages": 10,
            })
            wrong_download = make_download_pdf(2025, "000001", "测试公司", 11)
            get.return_value = FakeStreamResponse([wrong_download])
            mismatch = collect.cache_report(mutated_row)
            self.assertIn("附件内容与锁定 SHA-256 不一致", mismatch["error"])
            self.assertEqual(mutated_path.read_bytes(), old_bytes)
            self.assertFalse(list(pdf_dir.glob("tmp*")))

    def test_download_slots_cap_concurrency(self) -> None:
        pdf_dir = self.root / "pdf"
        pdf_dir.mkdir()
        content = make_download_pdf(2025, "000001", "测试公司", 10)
        ids: list[str] = []
        used: set[int] = set()
        candidate = 700000
        while len(ids) < 3:
            rid = str(candidate)
            candidate += 1
            slot = hash(rid) % len(collect._PDF_LOCKS)
            if slot not in used:
                used.add(slot)
                ids.append(rid)
        rows = [
            {
                "code": "000001", "company": "测试公司", "year": 2025,
                "title": "测试公司：2025年年度报告", "announcement_id": rid,
                "disclosure_date": "2026-03-01",
                "url": f"https://static.cninfo.com.cn/finalpage/2026-03-01/{rid}.PDF",
            }
            for rid in ids
        ]
        lock = threading.Lock()
        active = [0]
        peak = [0]
        calls = [0]
        entered_two = threading.Event()
        release = threading.Event()

        def on_iter() -> None:
            with lock:
                calls[0] += 1
                active[0] += 1
                peak[0] = max(peak[0], active[0])
                if active[0] == 2:
                    entered_two.set()
            release.wait(5)

        def on_exit() -> None:
            with lock:
                active[0] -= 1

        def fake_get(*args: Any, **kwargs: Any) -> FakeStreamResponse:
            return FakeStreamResponse([content], on_iter=on_iter, on_exit=on_exit)

        results: list[dict[str, Any]] = []
        errors: list[BaseException] = []

        def worker(row: dict[str, Any]) -> None:
            try:
                results.append(collect.cache_report(row))
            except BaseException as exc:  # pragma: no cover - 失败时供断言诊断
                errors.append(exc)

        with patch.object(collect, "pdf_path_for", side_effect=lambda rid: pdf_dir / f"{rid}.pdf"), \
                patch.object(collect, "PDF_LIMIT"), \
                patch.object(collect.requests, "get", side_effect=fake_get):
            threads = [threading.Thread(target=worker, args=(row,)) for row in rows]
            for thread in threads:
                thread.start()
            self.assertTrue(entered_two.wait(3), "并发下载未达到两个槽位")
            # 槽位上限为 2，第三条下载应等待槽位释放。
            self.assertEqual(calls[0], 2)
            self.assertEqual(active[0], 2)
            release.set()
            for thread in threads:
                thread.join(5)
                self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 3)
        self.assertTrue(all("error" not in result for result in results))
        self.assertEqual(peak[0], 2)
        self.assertEqual(calls[0], 3)

    def test_lookup_company_keeps_tls_verification(self) -> None:
        stock = Mock()
        stock.json.return_value = [{
            "category": "A股", "code": "920001", "zwjc": "纬达光电",
            "orgId": "9900037542", "delisted": "false",
        }]
        announcement = Mock()
        announcement.json.return_value = {
            "announcements": [{"secCode": "920001", "orgId": "9900037542", "pageColumn": "BJS"}]
        }
        with patch.object(collect, "QUERY_LIMIT"), \
                patch.object(collect.requests, "post", side_effect=[stock, announcement]) as post:
            company = collect.lookup_company("920001")
            self.assertEqual(company.exchange, "bse")
            self.assertEqual(post.call_count, 2)
            for call in post.call_args_list:
                self.assertNotIn("verify", call.kwargs)


class CoverageStateVerifyTests(unittest.TestCase):
    """矩阵 2：公司×年覆盖状态机与 PDF 句柄释放。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def snapshots(self) -> tuple[dict[str, Any], dict[str, Any]]:
        capco = {
            "standard": "测试行业分类", "as_of": "2026-06-30",
            "source": {"sha256": "0" * 64},
            "mappings": {"600048": {
                "sector_code": "K", "sector_name": "房地产业",
                "industry_code": "70", "industry_name": "房地产业", "source_page": 1,
            }},
        }
        csi = {
            "standard": "测试指数", "as_of": "2026-12-15",
            "source": {}, "mappings": {"600048": "沪深300"},
        }
        return capco, csi

    def test_pre_listing_and_five_state_coverage(self) -> None:
        company = CompanyConfig("600048", "保利发展", "9900000161", "sse", "A股", "2023-06-01")
        self.assertTrue(company.pre_listing(2022))
        self.assertFalse(company.pre_listing(2023))
        self.assertFalse(company.pre_listing(2024))
        self.assertFalse(CompanyConfig("600048", "保利发展", "x", "sse", "A股").pre_listing(2000))

        config_path = self.root / "config.json"
        save_json(config_path, {
            "first_year": 2022, "last_year": 2026, "disclosures_until": "2026-12-31",
            "companies": [asdict(company)],
        })
        loaded = load_config(config_path)
        self.assertEqual(loaded.companies[0].listed_date, "2023-06-01")
        self.assertTrue(loaded.companies[0].pre_listing(2022))

        stage = self.root / "stage"
        cache = self.root / "cache"
        cache.mkdir()
        ledgers = self.root / "ledgers"
        ledgers.mkdir()
        save_json(config_path, {
            "first_year": 2022, "last_year": 2026, "disclosures_until": "2026-12-31",
            "companies": [asdict(company)],
        })
        save_json(stage / "companies.json", load_json(config_path))
        reports = [
            {"code": company.code, "year": 2025, "announcement_id": "1001"},
            {"code": company.code, "year": 2026, "announcement_id": "1002"},
        ]
        save_json(stage / "reports.json", {"reports": reports})
        save_json(ledgers / "2025.json", {"companies": [{"code": company.code}]})
        engine = SimpleNamespace(
            ledgers=ledgers, dry_run=False,
            reasons={
                (company.code, 2026, "ledger"): "上年无可核对计划",
                (company.code, 2026, "plan"): "未定位到计划章节",
            },
        )
        failures = {(company.code, 2024): "公告下载超时"}
        with patch.object(sync, "CACHE_DIR", cache):
            sync._coverage(stage, engine, failures, (company,))
        coverage = load_json(stage / "reports.json")["coverage"]
        by_year = {row["year"]: row for row in coverage}
        self.assertEqual(
            [by_year[year]["status"] for year in range(2022, 2027)],
            ["尚未上市", "未披露", "采集失败", "已对账", "无可核对计划"],
        )
        self.assertEqual(by_year[2022]["reason"], "上市日期 2023-06-01")
        self.assertIn("公告查询未发现", by_year[2023]["reason"])
        self.assertEqual(by_year[2024]["reason"], "公告下载超时")
        self.assertEqual(by_year[2025]["reason"], "已有年度账本")
        self.assertEqual(by_year[2026]["reason"], "上年无可核对计划")
        self.assertEqual(by_year[2026]["plan_reason"], "未定位到计划章节")
        self.assertEqual(load_json(cache / "coverage.json"), coverage)

    def test_coverage_missing_reason_dry_run_and_failure(self) -> None:
        company = CompanyConfig("600048", "保利发展", "x", "sse", "A股")
        stage = self.root / "stage"
        cache = self.root / "cache"
        cache.mkdir()
        ledgers = self.root / "ledgers"
        ledgers.mkdir()
        save_json(stage / "companies.json", {
            "first_year": 2024, "last_year": 2025, "disclosures_until": "2026-01-01",
            "companies": [{k: v for k, v in asdict(company).items() if v is not None}],
        })
        reports = [
            {"code": company.code, "year": 2024, "announcement_id": "1001"},
            {"code": company.code, "year": 2025, "announcement_id": "1002"},
        ]
        save_json(stage / "reports.json", {"reports": reports})

        # 免费估算模式缺少对账结果：仍记为无可核对计划并给默认原因。
        engine_dry = SimpleNamespace(ledgers=ledgers, dry_run=True, reasons={})
        with patch.object(sync, "CACHE_DIR", cache):
            sync._coverage(stage, engine_dry, {}, (company,))
        dry = {row["year"]: row for row in load_json(cache / "coverage.json")}
        self.assertEqual((dry[2024]["status"], dry[2025]["status"]), ("无可核对计划", "无可核对计划"))
        self.assertIn("尚未执行抽取", dry[2025]["reason"])

        # 正式模式缺少具体原因：标记采集失败并登记失败原因。
        save_json(stage / "reports.json", {"reports": reports})
        failures: dict[tuple[str, int], str] = {}
        engine_real = SimpleNamespace(ledgers=ledgers, dry_run=False, reasons={})
        with patch.object(sync, "CACHE_DIR", cache):
            sync._coverage(stage, engine_real, failures, (company,))
        real = {row["year"]: row for row in load_json(cache / "coverage.json")}
        self.assertEqual(real[2025]["status"], "采集失败")
        self.assertIn("缺少对账结果或规范留空原因", real[2025]["reason"])
        self.assertIn((company.code, 2025), failures)

    def test_empty_plan_and_ledger_require_concrete_reason(self) -> None:
        for field in ("plans", "items"):
            self.assertEqual(_empty_reason({field: [{"x": 1}]}, field), "")
            self.assertEqual(_empty_reason({field: [], "reason": "具体原因"}, field), "具体原因")
            for bad in (
                {field: []},
                {field: [], "reason": ""},
                {field: [], "reason": "   "},
                {field: [], "reason": "可以", "extra": 1},
            ):
                with self.subTest(field=field, payload=bad), self.assertRaisesRegex(
                    ValueError, "留空须单独给出具体原因"
                ):
                    _empty_reason(bad, field)

        settings = {
            "DEEPSEEK_API_KEY": "test-key",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
            "DEEPSEEK_MODEL": "deepseek-flash",
        }
        company = CompanyConfig("000002", "测试公司", "org", "szse", "A股")
        report = {
            "code": company.code, "company": company.name, "year": 2024,
            "title": "2024年年度报告", "announcement_id": "3001",
            "disclosure_date": "2025-03-01",
            "url": "https://static.cninfo.com.cn/finalpage/2025-03-01/3001.PDF",
            "sha256": "a" * 64,
        }
        with patch.object(extract, "deepseek_settings", return_value=settings), \
                patch.object(extract, "build_plan_context", return_value="=== PDF物理第 1 页 ===\n计划原文\n"), \
                patch.object(extract.requests, "post") as post:
            engine = Engine(
                cache=self.root / "cache", plans=self.root / "plans",
                ledgers=self.root / "ledgers",
            )
            # 空计划缺少 reason：三次校验失败后隔离。
            post.return_value = api_response({"plans": []})
            self.assertEqual(extract.extract_plans_for_company(engine, company, [report]), [])
            queue = load_json(self.root / "cache/review_queue/plan-000002-2024.json")
            self.assertEqual(len(queue["attempts"]), 3)
            self.assertTrue(all("留空须单独给出具体原因" in a["error"] for a in queue["attempts"]))
            self.assertFalse((self.root / "plans/000002.json").exists())

            # 补齐具体 reason 后通过并登记原因。
            post.return_value = api_response({"plans": [], "reason": "年报未披露具体经营计划"})
            engine.isolated = 0
            self.assertEqual(extract.extract_plans_for_company(engine, company, [report]), [])
            self.assertEqual(engine.reasons[(company.code, 2024, "plan")], "年报未披露具体经营计划")
            self.assertFalse((self.root / "plans/000002.json").exists())

            # 空对账缺少 reason 同样被拒绝。
            plan_report = dict(report, year=2023, announcement_id="3000", sha256="b" * 64)
            result_report = dict(report, year=2024, announcement_id="3001", sha256="a" * 64)
            plans = [{
                "report_id": "3000", "planning_year": 2024, "source_page": 1,
                "source_quote": "计划原文",
            }]
            ledger_engine = Engine(
                cache=self.root / "cache2", plans=self.root / "plans",
                ledgers=self.root / "ledgers2",
            )
            with patch.object(extract, "build_plan_context",
                              return_value="=== PDF物理第 1 页 ===\n计划原文\n"), \
                    patch.object(extract, "build_result_context",
                                 return_value="=== PDF物理第 1 页 ===\n实绩原文\n"):
                post.side_effect = [api_response({"items": []}) for _ in range(3)]
                extract.extract_ledger_for_company_year(
                    ledger_engine, plan_report, result_report, plans
                )
                queue = load_json(self.root / "cache2/review_queue/ledger-000002-2024.json")
                self.assertEqual(len(queue["attempts"]), 3)
                self.assertTrue(all("留空须单独给出具体原因" in a["error"] for a in queue["attempts"]))

                post.side_effect = None
                post.return_value = api_response({"items": [], "reason": "无同口径段落可引用"})
                fresh = Engine(
                    cache=self.root / "cache3", plans=self.root / "plans",
                    ledgers=self.root / "ledgers3",
                )
                extract.extract_ledger_for_company_year(fresh, plan_report, result_report, plans)
                self.assertEqual(
                    fresh.reasons[(company.code, 2024, "ledger")], "无同口径段落可引用"
                )

    def build_verify_files(self) -> dict[str, Path]:
        root = self.root / "verify"
        code = "600048"
        name = "保利发展"
        paths = {
            "config": root / "companies.json",
            "manifest": root / "reports.json",
            "index": root / "sections.json",
            "plans": root / "plans",
            "ledgers": root / "ledgers",
        }
        paths["plans"].mkdir(parents=True, exist_ok=True)
        paths["ledgers"].mkdir(parents=True, exist_ok=True)
        save_json(paths["config"], {
            "first_year": 2022, "last_year": 2025, "disclosures_until": "2026-01-01",
            "companies": [{
                "code": code, "name": name, "org_id": "9900000161",
                "exchange": "sse", "market": "A股", "listed_date": "2023-06-01",
            }],
        })
        r24 = {
            "code": code, "company": name, "year": 2024, "title": "2024年年度报告",
            "announcement_id": "1001", "disclosure_date": "2025-03-01",
            "url": "https://static.cninfo.com.cn/finalpage/2025-03-01/1001.PDF",
            "sha256": "a" * 64, "pages": 10,
        }
        r25 = {
            **r24, "year": 2025, "title": "2025年年度报告", "announcement_id": "1002",
            "disclosure_date": "2026-03-01",
            "url": "https://static.cninfo.com.cn/finalpage/2026-03-01/1002.PDF",
            "sha256": "b" * 64,
        }
        coverage = [
            {"code": code, "year": 2022, "status": "尚未上市", "reason": "上市日期 2023-06-01"},
            {"code": code, "year": 2023, "status": "未披露", "reason": "公告查询未发现该年度完整年报"},
            {"code": code, "year": 2024, "status": "无可核对计划", "reason": "公告已披露，尚未执行抽取"},
            {"code": code, "year": 2025, "status": "已对账", "reason": "已有年度账本"},
        ]
        save_json(paths["manifest"], {"as_of": "2026-01-01", "reports": [r24, r25], "coverage": coverage})
        save_json(paths["index"], [
            dict(r24, sections=[], reason="无计划章节"),
            dict(r25, sections=[], reason="无计划章节"),
        ])
        save_json(paths["ledgers"] / "2025.json", {
            "schema_version": "2.0", "execution_year": 2025,
            "plan_report_year": 2024, "result_report_year": 2025,
            "companies": [{
                "code": code, "plan_report_id": "1001", "result_report_id": "1002",
                "score": None,
                "target_shift": {
                    "topic": "收入", "summary": "保持增长", "question": "明年能否延续",
                    "before_page": 1, "before_quote": "计划原文",
                    "next_page": 1, "next_quote": "新计划原文",
                },
                "items": [{
                    "id": "600048-2025-01", "metric": "营业收入",
                    "target": "增长10%", "actual": "待核实", "status": "待核实",
                    "plan_page": 1, "plan_quote": "计划原文",
                    "result_page": None, "result_quote": None,
                    "target_type": "可验事项", "counts_in_summary": True,
                    "parent_id": None, "evaluation": None,
                }],
            }],
        })
        paths["root"] = root
        return paths

    def run_isolated_verify(self, paths: dict[str, Path]) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with patch.object(verify, "CACHE_DIR", self.root / "verify_cache"), \
                patch.object(verify, "snapshots", return_value=self.snapshots()), \
                redirect_stdout(out), redirect_stderr(err):
            code = verify.run_verify(
                skip_pdf_check=True, config=paths["config"], manifest_path=paths["manifest"],
                index=paths["index"], plans=paths["plans"], ledgers=paths["ledgers"],
            )
        return code, out.getvalue() + err.getvalue()

    def test_verify_rejects_unaligned_native_and_forged_backfill(self) -> None:
        paths = self.build_verify_files()
        plan = dict(report_year=2024, planning_year=2025, report_id="1001", topic="收入",
                    plan_summary="收入增长", source_page=1, source_quote="计划原文", target_type="可验事项")
        ledger_path = paths["ledgers"] / "2025.json"
        ledger = load_json(ledger_path)
        item = ledger["companies"][0]["items"][0]
        # 即便公司和年份碰巧在历史清单内，未标注或冒用标记的其他公告都不能跳过核验。
        for origin in ({}, {"target_type_source": "backfill"}):
            source = {**plan, **origin}
            for label, sources, change in (
                ("对齐", [source], {}),
                ("LEN", [source, source], {}),
                ("QUOTE", [source], {"plan_quote": "其他原句"}),
                ("PAGE", [source], {"plan_page": 2}),
                ("STATUS", [source], {"target_type": "方向表述", "status": "方向性"}),
            ):
                with self.subTest(origin=origin, label=label):
                    save_json(paths["plans"] / "600048.json", dict(
                        schema_version="1.0", company=dict(code="600048", name="保利发展"), plans=sources))
                    ledger["companies"][0]["items"] = [{**item, **change}]
                    save_json(ledger_path, ledger)
                    result, output = self.run_isolated_verify(paths)
                    if label == "对齐":
                        self.assertEqual(result, 0, output)
                    else:
                        self.assertEqual(result, 1, output)
                        self.assertIn("须保留全部计划" if label == "LEN" else "与原计划或分型不符", output)

    def test_backfill_schema_and_routing(self) -> None:
        data = dict(schema_version="1.0", company=dict(code="600048", name="保利发展"))
        base = dict(report_year=2024, planning_year=2025, report_id="1001", topic="收入",
                    plan_summary="收入增长", source_page=1, source_quote="营收增长10%",
                    target_type_source="backfill")
        valid = dict(base, target_type="数值")
        validate_plan_file(dict(data, plans=[valid]))
        for invalid in (base, dict(valid, target_type_source="legacy"), dict(valid, target_type="其他")):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                validate_plan_file(dict(data, plans=[invalid]))
        with self.assertRaisesRegex(ValueError, "回填分型与路由不符"):
            validate_plan_file(dict(data, plans=[dict(valid, target_type="方向表述")]))
        native = dict(valid)
        del native["target_type_source"]
        with self.assertRaisesRegex(ValueError, "同一公告"):
            validate_plan_file(dict(data, plans=[valid, native]))
        validate_plan_file(dict(data, plans=[valid, dict(native, report_id="1002",
                                                         report_year=2025, planning_year=2026)]))

    def test_backfill_requires_exact_published_pair(self) -> None:
        plan = dict(report_id="1001", target_type_source="backfill", target_type="数值")
        company = dict(code="600048", items=[dict(id="600048-2025-01", status="方向性")])
        locks = {"600048-2025": digest([[plan], company])}
        self.assertTrue(verify._matches_backfill([plan], company, 2025, locks))
        self.assertFalse(verify._matches_backfill([plan, plan], company, 2025, locks))
        self.assertFalse(verify._matches_backfill([plan], dict(company, items=[]), 2025, locks))
        self.assertFalse(verify._matches_backfill([plan], company, 2026, locks))
        del plan["target_type_source"]
        locks["600048-2025"] = digest([[plan], company])
        self.assertFalse(verify._matches_backfill([plan], company, 2025, locks))

    def test_verify_accepts_new_stock_states_and_rejects_bad_reasons(self) -> None:
        paths = self.build_verify_files()
        code, output = self.run_isolated_verify(paths)
        self.assertEqual(code, 0, output)
        self.assertIn("公司配置: 1 家公司", output)
        self.assertIn("年度对账账本", output)

        # 无可核对计划缺少具体 reason 被 verify 拒绝。
        manifest = load_json(paths["manifest"])
        bad_coverage = [dict(row) for row in manifest["coverage"]]
        bad_coverage[2]["reason"] = ""
        save_json(paths["manifest"], {**manifest, "coverage": bad_coverage})
        code, output = self.run_isolated_verify(paths)
        self.assertEqual(code, 1)
        self.assertIn("缺少覆盖原因", output)

        # 采集失败记录被 verify 拒绝。
        failed_reports = [
            dict(manifest["reports"][0], error="下载超时"),
            manifest["reports"][1],
        ]
        failure_coverage = [dict(row) for row in manifest["coverage"]]
        failure_coverage[2].update(status="采集失败", reason="下载超时")
        save_json(paths["manifest"], {
            **manifest, "reports": failed_reports, "coverage": failure_coverage,
        })
        code, output = self.run_isolated_verify(paths)
        self.assertEqual(code, 1)
        self.assertIn("采集失败记录", output)

        # 上市前年份出现年报与「尚未上市」状态冲突。
        save_json(paths["manifest"], {**manifest, "reports": [manifest["reports"][0]]})
        save_json(paths["index"], [dict(manifest["reports"][0], sections=[], reason="无计划章节")])
        pre_report = {**manifest["reports"][0], "year": 2022, "announcement_id": "1000"}
        conflict_reports = [pre_report, manifest["reports"][0]]
        pre_coverage = [dict(row) for row in manifest["coverage"]]
        pre_coverage[0]["reason"] = "上市日期 2023-06-01"
        save_json(paths["manifest"], {
            **manifest, "reports": conflict_reports, "coverage": pre_coverage,
        })
        save_json(paths["index"], [
            dict(r, sections=[], reason="无计划章节") for r in conflict_reports
        ])
        # 2024 年报还在清单内，2025 对账引用的报告 1002 缺失，允许同时出现其他错误。
        code, output = self.run_isolated_verify(paths)
        self.assertEqual(code, 1)
        self.assertIn("上市日期与年报或覆盖状态冲突", output)

    def test_company_documents_closes_all_on_normal_and_error_paths(self) -> None:
        first = Mock()
        second = Mock()
        with patch.object(verify, "pdf_path_for",
                          side_effect=lambda rid: Path("/fake") / f"{rid}.pdf"), \
                patch.object(verify.fitz, "open", side_effect=[first, second]) as opened:
            with verify.company_documents() as get_doc:
                self.assertIs(get_doc("100"), get_doc("100"))
                self.assertIs(get_doc("200"), second)
                opened.assert_called()
            first.close.assert_called_once_with()
            second.close.assert_called_once_with()

        first = Mock()
        second = Mock()
        with patch.object(verify, "pdf_path_for",
                          side_effect=lambda rid: Path("/fake") / f"{rid}.pdf"), \
                patch.object(verify.fitz, "open", side_effect=[first, second]):
            with self.assertRaises(ValueError):
                with verify.company_documents() as get_doc:
                    get_doc("100")
                    get_doc("200")
                    raise ValueError("核验异常")
            first.close.assert_called_once_with()
            second.close.assert_called_once_with()

        first = Mock()
        with patch.object(verify, "pdf_path_for",
                          side_effect=lambda rid: Path("/fake") / f"{rid}.pdf"), \
                patch.object(verify.fitz, "open", side_effect=[first, OSError("打开失败")]):
            with self.assertRaises(OSError):
                with verify.company_documents() as get_doc:
                    get_doc("100")
                    get_doc("200")
            first.close.assert_called_once_with()

    def test_run_verify_closes_pdf_documents_per_company(self) -> None:
        root = self.root / "closure"
        code = "600048"
        name = "保利发展"
        plans = root / "plans"
        ledgers = root / "ledgers"
        pdfs = root / "pdfs"
        plans.mkdir(parents=True, exist_ok=True)
        ledgers.mkdir(parents=True, exist_ok=True)
        pdfs.mkdir(parents=True, exist_ok=True)
        for rid in ("3001", "3002"):
            (pdfs / f"{rid}.pdf").write_bytes(f"dummy-pdf-{rid}".encode())
        sha = {rid: compute_sha256(pdfs / f"{rid}.pdf") for rid in ("3001", "3002")}
        config = root / "companies.json"
        save_json(config, {
            "first_year": 2024, "last_year": 2025, "disclosures_until": "2026-01-01",
            "companies": [{
                "code": code, "name": name, "org_id": "9900000161",
                "exchange": "sse", "market": "A股",
            }],
        })
        reports = [
            {
                "code": code, "company": name, "year": 2024, "title": "2024年年度报告",
                "announcement_id": "3001", "disclosure_date": "2025-03-01",
                "url": "https://static.cninfo.com.cn/finalpage/2025-03-01/3001.PDF",
                "sha256": sha["3001"], "pages": 1,
            },
            {
                "code": code, "company": name, "year": 2025, "title": "2025年年度报告",
                "announcement_id": "3002", "disclosure_date": "2026-03-01",
                "url": "https://static.cninfo.com.cn/finalpage/2026-03-01/3002.PDF",
                "sha256": sha["3002"], "pages": 1,
            },
        ]
        coverage = [
            {"code": code, "year": 2024, "status": "无可核对计划", "reason": "无上年计划"},
            {"code": code, "year": 2025, "status": "已对账", "reason": "已有年度账本"},
        ]
        manifest = root / "reports.json"
        save_json(manifest, {"as_of": "2026-01-01", "reports": reports, "coverage": coverage})
        index = root / "sections.json"
        save_json(index, [
            dict(reports[0], sections=[{"kind": "plan", "title": "经营计划", "first": 1, "last": 1}]),
            dict(reports[1], sections=[], reason="无计划章节"),
        ])
        plan_file = plans / f"{code}.json"
        save_json(plan_file, {
            "schema_version": "1.0",
            "company": {"code": code, "name": name},
            "plans": [{
                "report_year": 2024, "planning_year": 2025, "report_id": "3001",
                "topic": "收入", "plan_summary": "收入增长", "source_page": 1,
                "source_quote": "计划原文",
            }],
        })
        ledger_file = ledgers / "2025.json"
        save_json(ledger_file, {
            "schema_version": "2.0", "execution_year": 2025,
            "plan_report_year": 2024, "result_report_year": 2025,
            "companies": [{
                "code": code, "plan_report_id": "3001", "result_report_id": "3002",
                "score": None,
                "target_shift": {
                    "topic": "收入", "summary": "保持增长", "question": "明年能否延续",
                    "before_page": 1, "before_quote": "计划原文",
                    "next_page": 1, "next_quote": "新计划原文",
                },
                "items": [{
                    "id": "600048-2025-01", "metric": "营业收入",
                    "target": "增长10%", "actual": "待核实", "status": "待核实",
                    "plan_page": 1, "plan_quote": "计划原文",
                    "result_page": 1, "result_quote": "实绩原文",
                    "target_type": "可验事项", "counts_in_summary": True,
                    "parent_id": None, "evaluation": None,
                }],
            }],
        })
        texts = {"3001": ["计划原文"], "3002": ["实绩原文 新计划原文"]}

        class Tracker:
            def __init__(self) -> None:
                self.opened = 0
                self.closed = 0
                self.active = 0
                self.peak = 0

        def make_opener(current: Tracker):
            def fake_open(path: Path) -> Any:
                rid = Path(path).stem
                current.opened += 1
                current.active += 1
                current.peak = max(current.peak, current.active)

                class CountingDoc:
                    def __init__(self, pages: list[str]) -> None:
                        self.pages = [FakePage(text) for text in pages]
                        self.closed_once = False

                    def __len__(self) -> int:
                        return len(self.pages)

                    def __getitem__(self, item: int) -> FakePage:
                        return self.pages[item]

                    def close(self) -> None:
                        if not self.closed_once:
                            self.closed_once = True
                            current.closed += 1
                            current.active -= 1

                return CountingDoc(texts[rid])

            return fake_open

        def call_verify(current: Tracker) -> tuple[int, str]:
            out, err = io.StringIO(), io.StringIO()
            with patch.object(verify, "pdf_path_for", side_effect=lambda rid: pdfs / f"{rid}.pdf"), \
                    patch.object(verify.fitz, "open", side_effect=make_opener(current)), \
                    patch.object(verify, "CACHE_DIR", root / "cache"), \
                    patch.object(verify, "snapshots", return_value=self.snapshots()), \
                    redirect_stdout(out), redirect_stderr(err):
                code_ = verify.run_verify(
                    skip_pdf_check=False, config=config, manifest_path=manifest,
                    index=index, plans=plans, ledgers=ledgers,
                )
            return code_, out.getvalue() + err.getvalue()

        tracker = Tracker()
        exit_code, output = call_verify(tracker)
        self.assertEqual(exit_code, 0, output)
        # 进程内按公告 ID 汇总校验：两份 PDF 各仅打开一次、立即关闭，峰值句柄为 1。
        self.assertEqual((tracker.opened, tracker.closed, tracker.active), (2, 2, 0))
        self.assertLessEqual(tracker.peak, 2)

        # 引文错位导致核验失败时，文档句柄也全部及时释放。
        plan_data = load_json(plan_file)
        plan_data["plans"][0]["source_quote"] = "不存在的原句"
        save_json(plan_file, plan_data)
        tracker2 = Tracker()
        exit_code, output = call_verify(tracker2)
        self.assertEqual(exit_code, 1)
        self.assertIn("未命中原句", output)
        self.assertEqual((tracker2.opened, tracker2.closed, tracker2.active), (2, 2, 0))
        self.assertLessEqual(tracker2.peak, 2)


class StageCheckpointTests(unittest.TestCase):
    """矩阵 3：阶段级断点续跑。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()

    def test_checkpoint_layout_reuse_fingerprint_and_invalid_cache(self) -> None:
        inputs = {"report": "abc", "version": "4"}
        work = Mock(return_value={"chunks": [1, 2]})
        with patch.object(sync, "CACHE_DIR", self.cache):
            output = sync._checkpoint("000001", 2025, "sections", inputs, work)
            self.assertEqual(output, {"chunks": [1, 2]})
            sha = digest(inputs)
            path = self.cache / "stages/000001/2025/sections" / f"{sha}.json"
            self.assertTrue(path.is_file())
            saved = load_json(path)
            self.assertEqual(saved["ok"], True)
            self.assertEqual(saved["input_sha"], sha)
            self.assertEqual(saved["output_sha"], digest(output))
            self.assertEqual(saved["output"], output)

            # 同一输入二次运行直接跳过。
            work2 = Mock(return_value={"chunks": [9]})
            self.assertEqual(
                sync._checkpoint("000001", 2025, "sections", inputs, work2),
                {"chunks": [1, 2]},
            )
            work2.assert_not_called()

            # 输入指纹变化自动重跑并写入新文件。
            changed = {"report": "abc", "version": "5"}
            work3 = Mock(return_value={"chunks": [3]})
            self.assertEqual(
                sync._checkpoint("000001", 2025, "sections", changed, work3),
                {"chunks": [3]},
            )
            work3.assert_called_once()
            self.assertTrue(
                (self.cache / "stages/000001/2025/sections" / f"{digest(changed)}.json").is_file()
            )

            # 缓存输出被篡改时自动重跑。
            tampered = load_json(path)
            tampered["output"] = {"chunks": [99]}
            save_json(path, tampered)
            work4 = Mock(return_value={"chunks": [4]})
            self.assertEqual(
                sync._checkpoint("000001", 2025, "sections", inputs, work4),
                {"chunks": [4]},
            )
            work4.assert_called_once()
            self.assertEqual(load_json(path)["output"], {"chunks": [4]})

            # 校验回调不通过时重跑。
            work5 = Mock(return_value={"chunks": [5]})
            self.assertEqual(
                sync._checkpoint(
                    "000001", 2025, "sections", inputs, work5,
                    valid=lambda value: value["chunks"] == [5],
                ),
                {"chunks": [5]},
            )
            work5.assert_called_once()

            # 失败记录不可当作空结果复用；返回错误字典也按失败处理。
            fail_work = Mock(side_effect=ValueError("网络中断"))
            with self.assertRaisesRegex(ValueError, "网络中断"):
                sync._checkpoint("000001", 2025, "pdf", {"id": "1"}, fail_work)
            failed_path = self.cache / "stages/000001/2025/pdf" / f"{digest({'id': '1'})}.json"
            failed = load_json(failed_path)
            self.assertEqual((failed["ok"], failed["error"]), (False, "网络中断"))
            self.assertNotIn("output", failed)

            retry_work = Mock(return_value={"pages": 10})
            self.assertEqual(
                sync._checkpoint("000001", 2025, "pdf", {"id": "1"}, retry_work),
                {"pages": 10},
            )
            retry_work.assert_called_once()
            self.assertEqual(load_json(failed_path)["ok"], True)

            error_output = Mock(return_value={"error": "解析失败"})
            with self.assertRaisesRegex(ValueError, "解析失败"):
                sync._checkpoint("000001", 2025, "catalog", {"x": 1}, error_output)
            error_path = self.cache / "stages/000001/2025/catalog" / f"{digest({'x': 1})}.json"
            self.assertEqual(load_json(error_path)["ok"], False)

    def test_batch_failure_isolated_and_rerun_only_failed_stage(self) -> None:
        calls = {"a_pdf": 0, "b_pdf": 0, "a_sections": 0}
        fail_once = [True]

        def work_a_pdf() -> str:
            calls["a_pdf"] += 1
            if fail_once[0]:
                fail_once[0] = False
                raise ValueError("公司 A PDF 下载失败")
            return "a-pdf-ok"

        def work_b_pdf() -> str:
            calls["b_pdf"] += 1
            return "b-pdf-ok"

        def work_a_sections() -> str:
            calls["a_sections"] += 1
            return "a-sections-ok"

        jobs = [
            ("000001", 2025, "pdf", {"report": "1"}, work_a_pdf),
            ("000002", 2025, "pdf", {"report": "2"}, work_b_pdf),
            ("000001", 2025, "sections", {"report": "1"}, work_a_sections),
        ]
        results: dict[tuple[str, int, str], Any] = {}
        failures: dict[tuple[str, int, str], str] = {}
        with patch.object(sync, "CACHE_DIR", self.cache):
            for code, year, stage, inputs, work in jobs:
                try:
                    results[(code, year, stage)] = sync._checkpoint(code, year, stage, inputs, work)
                except ValueError as exc:
                    failures[(code, year, stage)] = str(exc)
            self.assertEqual(set(failures), {("000001", 2025, "pdf")})
            self.assertEqual(results[("000002", 2025, "pdf")], "b-pdf-ok")
            self.assertEqual(results[("000001", 2025, "sections")], "a-sections-ok")
            self.assertEqual(calls, {"a_pdf": 1, "b_pdf": 1, "a_sections": 1})

            # 修复后重跑：仅补跑失败项，其他项直接复用断点。
            for code, year, stage, inputs, work in jobs:
                results[(code, year, stage)] = sync._checkpoint(code, year, stage, inputs, work)
            self.assertEqual(results[("000001", 2025, "pdf")], "a-pdf-ok")
            self.assertEqual(calls, {"a_pdf": 2, "b_pdf": 1, "a_sections": 1})
            failed_path = (
                self.cache / "stages/000001/2025/pdf" / f"{digest({'report': '1'})}.json"
            )
            self.assertEqual(load_json(failed_path)["ok"], True)

            # 单家输入指纹变化只重跑该家该阶段。
            changed_inputs = {"report": "2b"}
            self.assertEqual(
                sync._checkpoint("000002", 2025, "pdf", changed_inputs, work_b_pdf),
                "b-pdf-ok",
            )
            self.assertEqual(calls, {"a_pdf": 2, "b_pdf": 2, "a_sections": 1})


class BudgetGuardTests(unittest.TestCase):
    """矩阵 4：预算硬上限护栏。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "cache"
        self.plans = self.root / "plans"
        self.ledgers = self.root / "ledgers"
        for directory in (self.cache, self.plans, self.ledgers):
            directory.mkdir()

    def make_engine(
        self, *, max_cost: str | None = None, model: str = "deepseek-flash",
        base: str = "https://api.deepseek.com", dry_run: bool = False,
        defer_state: bool = False, cache: Path | None = None,
        plans: Path | None = None, ledgers: Path | None = None,
    ) -> Engine:
        settings = {
            "DEEPSEEK_API_KEY": "test-key",
            "DEEPSEEK_BASE_URL": base,
            "DEEPSEEK_MODEL": model,
        }
        with patch.object(extract, "deepseek_settings", return_value=settings):
            return Engine(
                dry_run=dry_run, cache=cache or self.cache,
                plans=plans or self.plans, ledgers=ledgers or self.ledgers,
                max_cost_rmb=max_cost, defer_state=defer_state,
            )

    def reserve_amount(self, prompt: str, model: str = "deepseek-flash") -> int:
        pin, pout = (9, 27) if model == "deepseek-v4-pro" else (2, 8)
        base = len((extract.SYSTEM + prompt).encode()) + 1024
        inputs = base * extract.ATTEMPTS + (extract.ATTEMPTS - 1) * extract.REPAIR_BYTES
        return extract.ATTEMPTS * (pin * inputs + pout * extract.MAX_TOKENS * extract.ATTEMPTS)

    def test_dry_reserve_includes_prior_without_spending(self) -> None:
        engine = self.make_engine(max_cost="0", dry_run=True)
        with patch.object(engine, "chat") as chat:
            engine.batch("ledger", "000001", 2025, ["1", "2"], "预演", dict, estimated_prior_chars=1500)
            chat.assert_not_called()
        self.assertEqual((engine.estimated_batches, engine.reserved_micro), (1, 0))
        self.assertEqual(engine.estimated_reserve_micro, self.reserve_amount("预演" + "文" * 1500))

    def test_reserve_formula_boundary_and_unknown_pricing(self) -> None:
        prompt = "测试"
        expected = self.reserve_amount(prompt)
        engine = self.make_engine(max_cost="10")
        self.assertEqual(engine.reserved_micro, 0)
        engine.reserve(prompt)
        self.assertEqual(engine.reserved_micro, expected)
        engine.reserve(prompt)
        self.assertEqual(engine.reserved_micro, expected * 2)

        pro_expected = self.reserve_amount(prompt, "deepseek-v4-pro")
        self.assertGreater(pro_expected, expected)
        pro = self.make_engine(max_cost="10", model="deepseek-v4-pro")
        pro.reserve(prompt)
        self.assertEqual(pro.reserved_micro, pro_expected)

        # 恰好等于上限允许，少一个微元即拒绝且不透支。
        boundary = self.make_engine(max_cost=f"{expected / 1_000_000:.6f}")
        boundary.reserve(prompt)
        self.assertEqual(boundary.reserved_micro, expected)
        tight = self.make_engine(max_cost=f"{(expected - 1) / 1_000_000:.6f}")
        with self.assertRaisesRegex(BudgetExceeded, "预算暂停"):
            tight.reserve(prompt)
        self.assertEqual(tight.reserved_micro, 0)

        # 未知计价模型或非官方接口带上限时显式拒绝，且不发起网络请求。
        for engine, label in (
            (self.make_engine(max_cost="10", model="deepseek-reasoner"), "未知模型"),
            (self.make_engine(max_cost="10", base="https://example.invalid/v1"), "未知接口"),
        ):
            with self.subTest(label=label), patch.object(extract.requests, "post") as post:
                with self.assertRaisesRegex(ValueError, "没有已配置的费用上界"):
                    engine.batch("plan", "000001", 2025, ["1"], prompt, lambda r: r)
                post.assert_not_called()
                with self.assertRaisesRegex(ValueError, "没有已配置的费用上界"):
                    engine.reserve(prompt)
                self.assertEqual(engine.reserved_micro, 0)

        # 不带上限时 reserve 不拦截（未知接口也不应误判）。
        uncapped = self.make_engine(base="https://example.invalid/v1")
        uncapped.reserve(prompt)
        self.assertEqual(uncapped.reserved_micro, 0)

        for bad in ("abc", "-1", "NaN", "Infinity"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "非负有限金额"):
                self.make_engine(max_cost=bad)

    def test_batch_budget_pause_preserves_checkpoint_without_overdraft(self) -> None:
        prompt = "测试"
        amount = self.reserve_amount(prompt)
        budget = f"{amount / 1_000_000:.6f}"
        engine = self.make_engine(max_cost=budget)
        response = api_response({"ok": True}, 100, 50)
        with patch.object(extract.requests, "post", return_value=response) as post:
            first = engine.batch("plan", "000001", 2025, ["1"], prompt, lambda r: r)
            self.assertEqual(first, {"ok": True})
            self.assertEqual(engine.reserved_micro, amount)
            self.assertEqual((engine.inputs, engine.outputs), (100, 50))
            self.assertEqual(post.call_count, 1)
            checkpoints = list((self.cache / "verified/plan-000001-2025").glob("*.json"))
            self.assertEqual(len(checkpoints), 1)
            saved = load_json(checkpoints[0])
            self.assertEqual(saved["ids"], ["1"])
            self.assertEqual(saved["response"], {"ok": True})

            # 第二批最坏费用超过剩余额度：直接抛错，不调用模型，不透支。
            with self.assertRaisesRegex(BudgetExceeded, "预算暂停"):
                engine.batch("ledger", "000001", 2025, ["1"], prompt, lambda r: r)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(engine.reserved_micro, amount)
            self.assertEqual((engine.inputs, engine.outputs), (100, 50))
            pause = load_json(self.cache / "budget_pause.json")
            self.assertEqual(
                (pause["code"], pause["year"], pause["stage"]),
                ("000001", 2025, "ledger"),
            )
            self.assertEqual(pause["reserved_micro"], amount)
            self.assertIn("预算暂停", pause["reason"])
            self.assertEqual(len(pause["input_sha"]), 64)
            self.assertTrue(checkpoints[0].is_file())
            self.assertFalse((self.cache / "verified/ledger-000001-2025").exists())

        # 每次同步运行使用独立额度。
        fresh = self.make_engine(max_cost=budget)
        fresh.reserve(prompt)
        self.assertEqual(fresh.reserved_micro, amount)

    def test_cli_supports_max_cost(self) -> None:
        parser = cli.build_parser()
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit):
            parser.parse_args(["sync", "--help"])
        self.assertIn("--max-cost-rmb", output.getvalue())
        args = parser.parse_args(["sync", "--max-cost-rmb", "12.5"])
        self.assertEqual(args.max_cost_rmb, "12.5")
        self.assertIsNone(parser.parse_args(["sync"]).max_cost_rmb)
        with patch.object(cli, "run_sync", return_value=0) as run_sync:
            code = cli.main(["sync", "--max-cost-rmb", "12.5", "--dry-run", "--limit", "1"])
        self.assertEqual(code, 0)
        run_sync.assert_called_once_with(
            pilot=False, dry_run=True, limit=1, force=False, max_cost_rmb="12.5",
        )

    def test_run_sync_returns_two_and_reuses_completed_checkpoint(self) -> None:
        root = self.root / "syncrun"
        cache = root / "cache"
        config_dir = root / "config"
        curated_plans = root / "curated/plans"
        curated_ledgers = root / "curated/ledgers"
        for directory in (cache, config_dir, curated_plans, curated_ledgers,
                          root / "data/manifest", root / "data/processed"):
            directory.mkdir(parents=True, exist_ok=True)
        config_path = config_dir / "companies.json"
        config_data = {
            "first_year": 2024, "last_year": 2025, "disclosures_until": "2026-01-01",
            "companies": [{
                "code": "000002", "name": "测试公司", "org_id": "org",
                "exchange": "szse", "market": "A股",
            }],
        }
        save_json(config_path, config_data)
        manifest_path = root / "data/manifest/reports.json"
        save_json(manifest_path, {"as_of": "2026-01-01", "reports": []})
        pilot_path = config_dir / "pilot_companies.json"
        save_json(pilot_path, config_data)
        real_load_config = load_config

        def fake_load_config(path: Any = None) -> Any:
            return real_load_config(path if path is not None else config_path)

        settings = {
            "DEEPSEEK_API_KEY": "test-key",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
            "DEEPSEEK_MODEL": "deepseek-flash",
        }
        rows = [{
            "code": "000002", "company": "测试公司", "year": 2025,
            "title": "2025年年度报告", "announcement_id": "1",
            "disclosure_date": "2026-03-01",
            "url": "https://static.cninfo.com.cn/finalpage/2026-03-01/1.PDF",
            "sha256": "a" * 64,
        }]

        def fake_process(engine: Engine, company: CompanyConfig, report_rows: list[Any]) -> None:
            engine.batch("plan", company.code, 2025, ["1"], "测试", lambda r: r, ())
            engine.batch("ledger", company.code, 2025, ["1"], "测试", lambda r: r, ())

        post_response = api_response({"ok": True}, 10, 5)
        with patch.object(sync, "CACHE_DIR", cache), \
                patch.object(sync, "CONFIG_PATH", config_path), \
                patch.object(sync, "PILOT_PATH", pilot_path), \
                patch.object(sync, "MANIFEST_PATH", manifest_path), \
                patch.object(sync, "SECTIONS_INDEX_PATH", root / "data/processed/sections.json"), \
                patch.object(sync, "CURATED_PLANS_DIR", curated_plans), \
                patch.object(sync, "CURATED_LEDGERS_DIR", curated_ledgers), \
                patch.object(sync, "WEB_DATA_PATH", root / "web/public/data"), \
                patch.object(sync, "load_config", side_effect=fake_load_config), \
                patch.object(sync, "_scan", Mock(return_value=rows)), \
                patch.object(sync, "_process", side_effect=fake_process), \
                patch.object(sync, "_coverage") as coverage, \
                patch.object(sync, "_publish", Mock(return_value=0)) as publish_mock, \
                patch.object(extract, "deepseek_settings", return_value=settings), \
                patch.object(extract.requests, "post", return_value=post_response) as post:
            self.assertEqual(sync.run_sync(max_cost_rmb="1.5"), 2)
            self.assertEqual(post.call_count, 1)
            pause = load_json(cache / "budget_pause.json")
            self.assertEqual((pause["code"], pause["year"], pause["stage"]),
                             ("000002", 2025, "ledger"))
            self.assertGreater(pause["reserved_micro"], 0)
            self.assertLessEqual(pause["reserved_micro"], 1_500_000)
            plan_ckpt = list((cache / "verified/plan-000002-2025").glob("*.json"))
            self.assertEqual(len(plan_ckpt), 1)
            self.assertFalse((cache / "verified/ledger-000002-2025").exists())
            self.assertFalse((cache / "publish.json").exists())
            self.assertEqual(publish_mock.call_count, 0)
            self.assertEqual(coverage.call_count, 0)

            # 放宽额度后重跑：已通过的计划批次直接复用，只补跑失败的对账批次。
            post.reset_mock()
            self.assertEqual(sync.run_sync(max_cost_rmb="3.0"), 0)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(publish_mock.call_count, 1)
            self.assertEqual(coverage.call_count, 1)
            ledger_ckpt = list((cache / "verified/ledger-000002-2025").glob("*.json"))
            self.assertEqual(len(ledger_ckpt), 1)


class SectionSliceTests(unittest.TestCase):
    """矩阵 5：跨行业财务表切片与切片内引文约束。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def open_pdf(self, name: str, pages: list[Any], toc: list[list[Any]] | None = None) -> fitz.Document:
        path = write_pdf(self.root / name, pages, toc)
        doc = fitz.open(path)
        self.addCleanup(doc.close)
        return doc

    def test_management_variants_and_outlook_boundaries(self) -> None:
        for start, outlook, stop in [
            ("第三章 管理层讨论与分析", "3.12 前景展望与应对措施", "第四章 环境、社会与治理(ESG)"),
            ("经营情况讨论及分析", "未来发展展望", "公司治理报告"),
            ("管理层讨论与分析", "经营计划", "公司治理、环境和社会"),
            ("董事长报告书", "未来展望", "业务概览"),
            ("董事会报告书", "本公司发展战略及经营计划", "财务报告"),
        ]:
            with self.subTest(start=start):
                doc = self.open_pdf(start + ".pdf", [
                    ["目录", start, outlook, stop], [start, "经营回顾", outlook, "计划首行"],
                    [start, "跨页续行"], [stop, "后续内容"], ["可持续发展报告", "后续章节"],
                ])
                lines = list(sections.iter_management_lines(doc))
                tracks = sections.resolve_section_ranges(lines)
                body = [lines[i][1] for i in tracks]
                self.assertEqual(lines[0][0], 2)
                self.assertIn("计划首行", body)
                self.assertIn("跨页续行", body)
                self.assertNotIn("后续内容", body)
                self.assertNotIn("后续章节", [row[1] for row in lines])

    def test_numbered_discussion_and_bank_income(self) -> None:
        for n in (7, 8):
            doc = self.open_pdf(f"银行{n}.pdf", [
                ["目录", f"{n}. 讨论与分析"], [f"{n}. 讨论与分析", "分析正文"],
                [f"{n}.6 展望", "计划正文"], ["展望续行", f"{n}.7 热点问题", "热点正文"],
                [f"{n + 1}. 股本变动"], ["合并利润表", "利息净收入"], ["净利润", "母公司利润表"],
                ["董事会报告"],
            ])
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual((lines[0][0], lines[-1][0]), (2, 4))
            body = [normalize_text(lines[i][1]) for i in sections.resolve_section_ranges(lines)]
            self.assertEqual(body, [f"{n}.6展望", "计划正文", "展望续行"])
            self.assertEqual(list(sections.table_pages(doc, range(5, 9), income=True)), [6, 7])
        tail = self.open_pdf("签署页.pdf", ["正文"] * 10 + ["董事会报告"])
        self.assertFalse(list(sections.iter_management_lines(tail)))

    def test_guide_and_empty_chapters(self) -> None:
        mdna = "管理层讨论与分析"
        doc = self.open_pdf("导览.pdf", [
            [mdna, "公司发展战略", "生产经营计划", "可能面对的风险"],
            [mdna, "经营讨论"], ["公司发展战略", "战略内容", "生产经营计划", "经营正文"],
            ["跨页续行"], ["可能面对的风险", "风险正文"],
        ], [[1, mdna, 1]])
        lines = list(sections.iter_management_lines(doc))
        self.assertEqual(lines[0][0], 2)
        self.assertEqual([lines[i][1] for i in sections.resolve_section_ranges(lines)],
                         ["公司发展战略", "战略内容", "生产经营计划", "经营正文", "跨页续行"])
        for lines in ([mdna], [mdna, "经营计划"]):
            path = write_pdf(self.root / "空.pdf", [lines])
            with patch.object(sections, "pdf_path_for", return_value=path), \
                    patch.object(sections, "SECTIONS_CACHE_DIR", self.root):
                with self.assertRaisesRegex(ValueError, "仅含标题"):
                    sections.extract_sections(dict(announcement_id="1", sha256=compute_sha256(path)))

    def test_embedded_value_table_and_chapter(self) -> None:
        for end in ("内含价值", "04 内含价值报告", "公司治理", "重要事项"):
            doc = self.open_pdf(end + ".pdf", [
                ["管理层讨论与分析", "指标", "上年度", "本年度", "内含价值", "表内数据"],
                ["可能面对的风险", "风险内容", "未来展望", "展望内容"],
                [end, "独立章节"],
            ])
            lines = list(sections.iter_management_lines(doc))
            self.assertEqual([lines[i][1] for i in sections.resolve_section_ranges(lines)],
                             ["未来展望", "展望内容"])

    def test_income_cut_before_equity_and_repeated_heading(self) -> None:
        for end in ["合并股东权益变动表", "母公司所有者权益变动表", "3、合并所 有 者 权 益 变 动 表"]:
            with self.subTest(end=end):
                doc = self.open_pdf(end + ".pdf", [
                    ["合并利润表项目注释之营业收入", "审计事项"],
                    ["合并及公司利润表", "营业收入 100"],
                    ["合并及公司利润表（续）", "净利润 8", "每股收益 0.2"],
                    ["财务报表", "二零二五年年报", "测试股份有限公司 177", end, "股本 20"],
                ])
                pages = sections.table_pages(doc, range(1, 5), income=True)
                self.assertEqual(list(pages), [2, 3])
                self.assertIn("每股收益", pages[3])
        doc = self.open_pdf("同页.pdf", [["合并利润表", "营业收入 10", "净利润 1", "股东权益变动表", "股本"]])
        page = sections.table_pages(doc, range(1, 2), income=True)[1]
        self.assertIn("净利润", page)
        self.assertNotIn("权益变动表", page)

    def test_table_pages_bank_insurance_units_and_negatives(self) -> None:
        # 银行：利息净收入，目录页跳过，母公司利润表出现即裁界。
        bank = self.open_pdf("bank.pdf", [
            ["目录", "合并利润表", "单位：元", "利息净收入 0"],
            ["合并利润表", "单位：元", "一、营业总收入 1,000.00",
             "利息净收入 (1,234.56)", "二、营业总支出 500.00", "五、净利润 200.00"],
            ["母公司利润表", "单位：元", "营业收入 0"],
        ])
        bank_pages = sections.table_pages(bank, range(1, 4), income=True)
        self.assertEqual(set(bank_pages), {2})
        self.assertIn("合并利润表", bank_pages[2])
        self.assertIn("单位：元", bank_pages[2])
        self.assertIn("一、营业总收入", bank_pages[2])
        self.assertIn("利息净收入 (1,234.56)", bank_pages[2])
        self.assertNotIn("母公司利润表", bank_pages[2])

        # 保险：保险服务收入，遇到现金流量表裁界。
        insurance = self.open_pdf("insurance.pdf", [
            ["合并利润表", "单位：万元", "保险服务收入 5,000.00",
             "已赚保费 4,800.00", "五、净利润 300.00"],
            ["现金流量表", "单位：万元", "经营活动现金流入 100.00"],
        ])
        insurance_pages = sections.table_pages(insurance, range(1, 3), income=True)
        self.assertEqual(set(insurance_pages), {1})
        self.assertIn("保险服务收入 5,000.00", insurance_pages[1])
        self.assertIn("单位：万元", insurance_pages[1])
        self.assertNotIn("现金流量表", insurance_pages[1])

        # 跨页续表 + 同页双表裁界 + 元/万元单位切换 + 括号负数与负号百分比。
        continued = self.open_pdf("continued.pdf", [
            ["合并利润表", "单位：元", "一、营业总收入 1,000,000,000.00",
             "其中：营业收入 900,000,000.00", "利息净收入 (1,234.56)",
             "二、营业总成本 800,000,000.00"],
            ["单位：万元", "三、营业利润 20.00", "四、利润总额 22.00",
             "减：所得税费用 5.00", "四、净利润 17.00",
             "归属于母公司股东的净利润 12.00", "其他综合收益 -12.3%",
             "五、每股收益 (0.12)", "母公司利润表", "单位：元",
             "营业收入 0", "归属于母公司股东的净利润 0"],
        ])
        continued_pages = sections.table_pages(continued, range(1, 3), income=True)
        self.assertEqual(set(continued_pages), {1, 2})
        first, second = continued_pages[1], continued_pages[2]
        self.assertTrue(first.startswith("合并利润表"))
        self.assertIn("单位：元", first)
        self.assertIn("一、营业总收入 1,000,000,000.00", first)
        self.assertIn("其中：营业收入 900,000,000.00", first)
        self.assertIn("利息净收入 (1,234.56)", first)
        self.assertTrue(second.startswith("单位：万元"))
        self.assertIn("四、净利润 17.00", second)
        self.assertIn("归属于母公司股东的净利润 12.00", second)
        self.assertIn("其他综合收益 -12.3%", second)
        self.assertIn("五、每股收益 (0.12)", second)
        self.assertNotIn("母公司利润表", second)
        self.assertNotIn("营业收入 0", second)
        self.assertNotIn("归属于母公司股东的净利润 0", second)

        # 单位在报表标题之前时从单位行开始切片（亿元）。
        before_title = self.open_pdf("before_title.pdf", [
            ["单位：亿元", "合并利润表", "一、营业总收入 1.00", "利息净收入 0.01"],
        ])
        page = sections.table_pages(before_title, range(1, 2), income=True)
        self.assertTrue(page[1].startswith("单位：亿元"))
        self.assertIn("合并利润表", page[1])
        self.assertIn("利息净收入 0.01", page[1])

    def test_table_pages_industrial_business_table_and_continuation(self) -> None:
        industrial = self.open_pdf("industrial.pdf", [
            ["第九节 管理层讨论与分析", "主营业务分析"],
            ["主营业务分行业情况", "制造业 营业收入 90 亿元", "毛利率 20.00%"],
            ["其中：新能源 营业收入 30 亿元", "毛利率 25.00%"],
            ["产销量情况", "销量 100 件"],
            ["成本分析表", "成本 70 亿元"],
        ])
        pages = sections.table_pages(industrial, range(1, 6), income=False)
        self.assertEqual(set(pages), {2, 3})
        self.assertIn("制造业 营业收入 90 亿元", pages[2])
        self.assertIn("新能源 营业收入 30 亿元", pages[3])
        self.assertNotIn("产销量情况", "".join(pages.values()))
        self.assertNotIn("成本分析表", "".join(pages.values()))

        same_page_end = self.open_pdf("business_end.pdf", [
            ["主营业务分行业情况", "制造业 营业收入 90 亿元",
             "成本分析表", "成本 70 亿元"],
        ])
        single = sections.table_pages(same_page_end, range(1, 2), income=False)
        self.assertEqual(set(single), {1})
        self.assertIn("制造业 营业收入 90 亿元", single[1])
        self.assertNotIn("成本分析表", single[1])
        self.assertNotIn("成本 70 亿元", single[1])

    def test_build_result_context_synthetic_pdf_and_budget(self) -> None:
        path = write_pdf(self.root / "context.pdf", [
            ["某公司 2024 年年度报告", "目录", "第一节 重要提示"],
            ["主要会计数据和财务指标", "营业收入 100 亿元", "归属于上市公司股东的净利润 10 亿元"],
            ["第九节 管理层讨论与分析", "主营业务分析", "主营业务分行业情况",
             "制造业 营业收入 90 亿元", "成本分析表", "成本 70 亿元"],
            ["产销量情况", "销量 100 件", "研发投入 5 亿元"],
            ["第十节 财务报告", "合并利润表", "单位：元", "一、营业总收入 1,000.00",
             "其中：营业收入 900.00", "利息净收入 (100.00)", "五、净利润 200.00",
             "归属于母公司股东的净利润 150.00", "母公司利润表", "单位：元",
             "营业收入 0", "归属于母公司股东的净利润 0"],
            ["第十一节 备查文件", "备查文件目录"],
        ], toc=[[1, "第一节 重要提示", 1], [1, "第九节 管理层讨论与分析", 3],
                [1, "第十节 财务报告", 5]])
        report = {
            "code": "600048", "company": "测试公司", "year": 2024,
            "title": "2024年年度报告", "announcement_id": "9001",
            "disclosure_date": "2025-03-01",
            "url": "https://static.cninfo.com.cn/finalpage/2025-03-01/9001.PDF",
            "sha256": compute_sha256(path), "pages": 6,
        }
        with patch.object(sections, "pdf_path_for", return_value=path):
            context = sections.build_result_context(report, include_income=True)
            self.assertIn("=== PDF物理第 5 页 ===", context)
            self.assertIn("=== PDF物理第 2 页 ===", context)
            self.assertIn("=== PDF物理第 3 页 ===", context)
            self.assertIn("=== PDF物理第 4 页 ===", context)
            self.assertIn("主要会计数据和财务指标", context)
            self.assertIn("一、营业总收入 1,000.00", context)
            self.assertIn("其中：营业收入 900.00", context)
            self.assertIn("利息净收入 (100.00)", context)
            self.assertIn("五、净利润 200.00", context)
            self.assertIn("归属于母公司股东的净利润 150.00", context)
            self.assertNotIn("母公司利润表", context)
            self.assertNotIn("备查文件目录", context)
            self.assertLessEqual(len(context), 30000)

            no_income = sections.build_result_context(report, include_income=False)
            self.assertNotIn("=== PDF物理第 5 页 ===", no_income)
            self.assertNotIn("合并利润表", no_income)
            self.assertIn("=== PDF物理第 2 页 ===", no_income)
            self.assertIn("主营业务分行业情况", no_income)

            truncated = sections.build_result_context(report, budget=100, include_income=True)
            self.assertLessEqual(len(truncated), 100)
            self.assertTrue(truncated.startswith("=== PDF物理第 5 页 ==="))
            slices = extract._slices(truncated)
            self.assertEqual(set(slices), {5})
            # 整本 PDF 中存在的原句若已落在截断后的输入切片之外，必须拒绝。
            row = {"plan_page": 5, "plan_quote": "归属于母公司股东的净利润 150.00"}
            errors: list[str] = []
            with fitz.open(path) as doc:
                extract._evidence(doc, slices, row, "plan", "计划第1条", errors)
            self.assertTrue(errors)
            self.assertIn("未命中本轮输入切片", " ".join(errors))

    def test_slices_and_evidence_reject_outside_and_unbounded_adjacent(self) -> None:
        parsed = extract._slices(
            "前言文字\n=== PDF物理第 2 页 ===\n目标原句 在这里\n=== PDF物理第 3 页 ===\n第三页内容\n"
        )
        self.assertEqual(parsed, {2: "目标原句在这里", 3: "第三页内容"})

        doc = FakeDoc(["第一页无关", "目标原句 在这里", "第三页无关", "第四页无关"])
        row = {"source_page": 2, "source_quote": "目标原句在这里"}
        errors: list[str] = []
        extract._evidence(doc, parsed, row, "source", "计划第1条", errors)
        self.assertEqual(errors, [])
        self.assertEqual(row["source_page"], 2)

        # 页码存在且原句在整本 PDF 中，但该页不在输入切片内：拒绝。
        row = {"source_page": 2, "source_quote": "目标原句在这里"}
        errors = []
        extract._evidence(doc, {1: "第一页无关"}, row, "source", "计划第1条", errors)
        self.assertEqual(row["source_page"], 2)
        self.assertTrue(errors)
        self.assertIn("不在本轮输入切片内", " ".join(errors))

        # 同页存在但原句落在截断切片之外：拒绝。
        row = {"source_page": 2, "source_quote": "目标原句在这里"}
        errors = []
        extract._evidence(doc, {2: "目标原句"}, row, "source", "计划第1条", errors)
        self.assertEqual(row["source_page"], 2)
        self.assertIn("未命中本轮输入切片", " ".join(errors))

        # 相邻页纠偏：两页都在输入切片内且原句在相邻页完整命中时允许。
        slices = {1: "第一页无关", 2: "目标原句在这里"}
        row = {"source_page": 1, "source_quote": "目标原句在这里"}
        errors = []
        extract._evidence(doc, slices, row, "source", "计划第1条", errors)
        self.assertEqual(errors, [])
        self.assertEqual(row["source_page"], 2)

        # 相邻页不在输入切片内：不得借用，即使该页确实存在于整本 PDF。
        slices = {1: "第一页无关", 3: "第三页无关"}
        row = {"source_page": 1, "source_quote": "目标原句在这里"}
        errors = []
        extract._evidence(doc, slices, row, "source", "计划第1条", errors)
        self.assertEqual(row["source_page"], 1)
        self.assertIn("第1页未命中", " ".join(errors))

        # 输入切片包含相邻页但原句并不在该 PDF 页中：不纠偏。
        doc_without_quote = FakeDoc(["第一页无关", "这里没有那句话"])
        errors = []
        row = {"source_page": 1, "source_quote": "目标原句在这里"}
        extract._evidence(doc_without_quote, slices, row, "source", "计划第1条", errors)
        self.assertEqual(row["source_page"], 1)
        self.assertTrue(errors)

        # 只允许相邻 ±1 页纠偏，跨两页不借用。
        row = {"source_page": 1, "source_quote": "目标原句在这里"}
        errors = []
        extract._evidence(doc, {1: "第一页无关", 2: "第二页无关", 3: "目标原句在这里"},
                          row, "source", "计划第1条", errors)
        self.assertEqual(row["source_page"], 1)
        self.assertTrue(errors)

        # 页码越界、类型错误、空原句均被拒绝。
        for bad_row, fragment in (
            ({"source_page": 9, "source_quote": "目标原句在这里"}, "越界"),
            ({"source_page": True, "source_quote": "目标原句在这里"}, "物理页须为整数"),
            ({"source_page": 2, "source_quote": "   "}, "原句不能为空"),
        ):
            errors = []
            extract._evidence(doc, parsed, bad_row, "source", "计划第1条", errors)
            self.assertTrue(errors)
            self.assertIn(fragment, " ".join(errors))

        # 缺字段由结构检查反馈，不重复报错。
        errors = []
        extract._evidence(doc, parsed, {"source_page": 2}, "source", "计划第1条", errors)
        self.assertEqual(errors, [])


class ManualLockAndSnapshotTests(unittest.TestCase):
    """矩阵 6：人工锁定防覆盖与并发编辑检测。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "cache"
        self.plans = self.root / "plans"
        self.ledgers = self.root / "ledgers"
        for directory in (self.cache, self.plans, self.ledgers):
            directory.mkdir()

    def make_engine(self, **overrides: Any) -> Engine:
        settings = {
            "DEEPSEEK_API_KEY": "test-key",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
            "DEEPSEEK_MODEL": "deepseek-flash",
        }
        options = dict(cache=self.cache, plans=self.plans, ledgers=self.ledgers)
        options.update(overrides)
        with patch.object(extract, "deepseek_settings", return_value=settings):
            return Engine(**options)

    def test_protected_and_accept_manual_lock_semantics(self) -> None:
        engine = self.make_engine()
        current = [{
            "report_year": 2024, "report_id": "3001", "topic": "收入",
            "plan_summary": "保持增长", "source_page": 1,
            "source_quote": "计划原文", "locked": True,
        }]
        self.assertTrue(engine.protected("plan-000002-2024", current))
        proposed = [dict(current[0], plan_summary="新的概括")]
        self.assertFalse(engine.accept("plan-000002-2024", current, proposed, ["3001"]))
        candidate = self.root / "cache/candidates/plan-000002-2024.json"
        self.assertTrue(candidate.is_file())
        self.assertEqual(load_json(candidate), {
            "current": current, "proposed": proposed, "ids": ["3001"],
        })
        self.assertEqual(engine.state, {})
        self.assertFalse((self.cache / "extract_state.json").exists())

        # 人工清单标记与无归属旧记录同样受保护。
        engine.state["manual"] = ["plan-000001-2024"]
        plain = [{"report_year": 2024, "report_id": "1"}]
        self.assertTrue(engine.protected("plan-000001-2024", plain))
        engine.state["manual"] = []
        self.assertTrue(engine.protected("plan-000002-2024", plain))

        # 引擎自动登记归属后，相同内容不再受保护，内容被改动则重新保护。
        engine.defer_state = True
        accepted = self.make_engine(defer_state=True)
        proposed_plan = [{"report_year": 2024, "report_id": "1", "topic": "收入"}]
        self.assertTrue(accepted.accept("plan-000001-2024", None, proposed_plan, ["1"]))
        self.assertEqual(accepted.state["plan-000001-2024"], ["1"])
        self.assertFalse(accepted.protected("plan-000001-2024", proposed_plan))
        self.assertTrue(accepted.protected(
            "plan-000001-2024", [dict(proposed_plan[0], topic="改过")]
        ))
        self.assertFalse((self.cache / "extract_state.json").exists())

        persistent = self.make_engine()
        self.assertTrue(persistent.accept("plan-000003-2024", None, proposed_plan, ["3"]))
        self.assertEqual(load_json(self.cache / "extract_state.json"), persistent.state)

        # 账本字典形态：任一子项带 locked 即整体保护。
        ledger_current = {
            "code": "000002", "plan_report_id": "1", "result_report_id": "2",
            "items": [{"id": "000002-2024-01", "locked": True}],
        }
        self.assertTrue(engine.protected("ledger-000002-2024", ledger_current))
        candidate = self.root / "cache/candidates/ledger-000002-2024.json"
        self.assertFalse(engine.accept(
            "ledger-000002-2024", ledger_current, {"code": "000002", "items": []}, ["1", "2"]
        ))
        self.assertTrue(candidate.is_file())

    def test_locked_and_manual_entries_survive_force_with_candidates(self) -> None:
        company = CompanyConfig("000002", "测试公司", "org", "szse", "A股")
        context = "=== PDF物理第 1 页 ===\n计划原文\n"
        report = {
            "code": company.code, "company": company.name, "year": 2024,
            "title": "2024年年度报告", "announcement_id": "3001",
            "disclosure_date": "2025-03-01",
            "url": "https://static.cninfo.com.cn/finalpage/2025-03-01/3001.PDF",
            "sha256": "a" * 64,
        }
        existing_locked = [{
            "report_year": 2024, "planning_year": 2025, "report_id": "3001",
            "topic": "收入", "plan_summary": "人工维护并锁定", "source_page": 1,
            "source_quote": "计划原文", "locked": True,
        }]
        plan_path = self.plans / "000002.json"
        save_json(plan_path, {
            "schema_version": "1.0",
            "company": {"code": company.code, "name": company.name},
            "plans": existing_locked,
        })
        original_text = plan_path.read_text(encoding="utf-8")
        engine = self.make_engine(force=True)
        proposed = [{
            "report_year": 2024, "planning_year": 2025, "report_id": "3001",
            "topic": "收入", "plan_summary": "模型自动抽取的差异", "source_page": 1,
            "source_quote": "计划原文",
        }]
        checked = {
            "schema_version": "1.0",
            "company": {"code": company.code, "name": company.name},
            "plans": proposed,
        }
        with patch.object(extract, "build_plan_context", return_value=context), \
                patch.object(engine, "batch", Mock(return_value=checked)) as batch:
            result = extract.extract_plans_for_company(engine, company, [report])
        self.assertEqual(result, existing_locked)
        self.assertEqual(plan_path.read_text(encoding="utf-8"), original_text)
        candidate = self.root / "cache/candidates/plan-000002-2024.json"
        self.assertEqual(load_json(candidate), {
            "current": existing_locked, "proposed": proposed, "ids": ["3001"],
        })
        batch.assert_called_once()

        # 非强制模式下已锁定条目直接跳过，不调用模型也不写候选。
        for path in (self.root / "cache/candidates").glob("*.json"):
            path.unlink()
        engine.force = False
        engine.skipped = 0
        with patch.object(extract, "build_plan_context", return_value=context), \
                patch.object(engine, "batch", Mock(return_value=checked)) as batch:
            self.assertEqual(extract.extract_plans_for_company(engine, company, [report]),
                             existing_locked)
        batch.assert_not_called()
        self.assertGreaterEqual(engine.skipped, 1)
        self.assertEqual(plan_path.read_text(encoding="utf-8"), original_text)
        self.assertFalse(list((self.root / "cache/candidates").glob("*.json")))

        # 既有人工维护但无归属记录（无 locked 标记）同样保留并写候选。
        manual_company = CompanyConfig("000001", "测试公司二", "org2", "szse", "A股")
        manual_existing = [{
            "report_year": 2024, "planning_year": 2025, "report_id": "4001",
            "topic": "利润", "plan_summary": "既有人工摘要", "source_page": 1,
            "source_quote": "计划原文",
        }]
        manual_path = self.plans / "000001.json"
        save_json(manual_path, {
            "schema_version": "1.0",
            "company": {"code": manual_company.code, "name": manual_company.name},
            "plans": manual_existing,
        })
        manual_report = dict(report, code=manual_company.code, company=manual_company.name,
                             announcement_id="4001", year=2024)
        manual_proposed = [{
            "report_year": 2024, "planning_year": 2025, "report_id": "4001",
            "topic": "利润", "plan_summary": "自动抽取差异", "source_page": 1,
            "source_quote": "计划原文",
        }]
        engine_manual = self.make_engine(force=True)
        with patch.object(extract, "build_plan_context", return_value=context), \
                patch.object(engine_manual, "batch", Mock(return_value={
                    "schema_version": "1.0",
                    "company": {"code": manual_company.code, "name": manual_company.name},
                    "plans": manual_proposed,
                })):
            result = extract.extract_plans_for_company(engine_manual, manual_company, [manual_report])
        self.assertEqual(result, manual_existing)
        self.assertEqual(load_json(manual_path)["plans"], manual_existing)
        candidate = self.root / "cache/candidates/plan-000001-2024.json"
        self.assertIsNotNone(candidate)
        self.assertTrue(candidate.is_file())

        # 账本整体保护：带 locked 标记的公司年度条目在 --force 下仅写候选。
        ledger_existing = {
            "code": "000002", "plan_report_id": "3001", "result_report_id": "3002",
            "score": None,
            "target_shift": {
                "topic": "收入", "summary": "保持增长", "question": "明年能否延续",
                "before_page": 1, "before_quote": "计划原文",
                "next_page": 1, "next_quote": "新计划原文",
            },
            "items": [{
                "id": "000002-2024-01", "metric": "营业收入",
                "target": "增长10%", "actual": "实绩原文", "status": "达标",
                "plan_page": 1, "plan_quote": "计划原文",
                "result_page": 1, "result_quote": "实绩原文",
                "target_type": "数值", "counts_in_summary": True,
                "parent_id": None, "evaluation": None, "locked": True,
            }],
        }
        ledger_file = self.ledgers / "2024.json"
        save_json(ledger_file, {
            "schema_version": "2.0", "execution_year": 2024,
            "plan_report_year": 2023, "result_report_year": 2024,
            "companies": [ledger_existing],
        })
        ledger_text = ledger_file.read_text(encoding="utf-8")
        plan_report = dict(report, year=2023, announcement_id="3001", sha256="c" * 64)
        result_report = dict(report, year=2024, announcement_id="3002", sha256="d" * 64)
        plans = [{
            "report_id": "3001", "planning_year": 2024, "source_page": 1,
            "source_quote": "计划原文",
        }]
        proposed_company = {
            **ledger_existing,
            "items": [{**ledger_existing["items"][0], "actual": "模型新实绩", "locked": False}],
        }
        ledger_engine = self.make_engine(force=True)
        with patch.object(extract, "build_plan_context", return_value="=== PDF物理第 1 页 ===\n计划原文\n"), \
                patch.object(extract, "build_result_context", return_value="=== PDF物理第 1 页 ===\n实绩原文\n"), \
                patch.object(ledger_engine, "batch", Mock(return_value={
                    "companies": [proposed_company],
                })) as batch:
            extract.extract_ledger_for_company_year(
                ledger_engine, plan_report, result_report, plans
            )
        batch.assert_called_once()
        self.assertEqual(ledger_file.read_text(encoding="utf-8"), ledger_text)
        candidate = self.root / "cache/candidates/ledger-000002-2024.json"
        self.assertEqual(load_json(candidate), {
            "current": ledger_existing,
            "proposed": proposed_company,
            "ids": ["3001", "3002"],
        })

    def test_source_snapshot_detects_external_manual_edit_and_blocks_publish(self) -> None:
        root = self.root / "snap"
        config = root / "config/companies.json"
        manifest = root / "data/manifest/reports.json"
        index = root / "data/processed/sections.json"
        plans = root / "data/curated/plans"
        ledgers = root / "data/curated/ledgers"
        for directory in (config.parent, manifest.parent, index.parent, plans, ledgers):
            directory.mkdir(parents=True, exist_ok=True)
        save_json(config, {"companies": []})
        save_json(manifest, {"reports": []})
        save_json(index, [])
        save_json(plans / "000002.json", {"plans": []})
        save_json(ledgers / "2024.json", {"companies": []})
        (plans / "ignored.txt").write_text("not json", encoding="utf-8")
        watched = [config, manifest, index, plans / "000002.json", ledgers / "2024.json"]
        with patch.object(sync, "CONFIG_PATH", config), \
                patch.object(sync, "MANIFEST_PATH", manifest), \
                patch.object(sync, "SECTIONS_INDEX_PATH", index), \
                patch.object(sync, "CURATED_PLANS_DIR", plans), \
                patch.object(sync, "CURATED_LEDGERS_DIR", ledgers):
            first = sync._source_snapshot()
            self.assertEqual(set(first), {str(path) for path in watched})
            self.assertNotIn(str(plans / "ignored.txt"), first)
            for path in watched:
                original = path.read_bytes()
                path.write_text("外部人工改动", encoding="utf-8")
                changed = sync._source_snapshot()
                self.assertNotEqual(changed[str(path)], first[str(path)])
                for other in watched:
                    if other != path:
                        self.assertEqual(changed[str(other)], first[str(other)])
                path.write_bytes(original)
                self.assertEqual(sync._source_snapshot(), first)

        # _publish 在切换前再次比对快照，检测到外部手动编辑立即拦截。
        with publish_sandbox(self.root / "guard", real_commit=False) as env:
            save_json(env.stage / "source.json", sync._source_snapshot())
            (env.targets / "plans/old.json").write_text('{"manual":"edit"}\n', encoding="utf-8")
            before = env.target_state()
            with self.assertRaisesRegex(ValueError, "同步期间正式数据有改动"):
                sync._publish(env.stage, env.engine)
            self.assertEqual(env.commit_calls, [])
            self.assertEqual(env.target_state(), before)

        # 没有外部编辑时快照校验通过并进入提交。
        with publish_sandbox(self.root / "guard_ok", real_commit=False) as env:
            save_json(env.stage / "source.json", sync._source_snapshot())
            self.assertEqual(sync._publish(env.stage, env.engine), 0)
            self.assertEqual(len(env.commit_calls), 1)


class PublishRecoveryTests(unittest.TestCase):
    """矩阵 7：两阶段原子发布、失败回退与硬中断恢复。"""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_publish_fault_injections_leave_targets_untouched(self) -> None:
        fault_cases = [
            ("核验失败", dict(verify_code=1), None, 1),
            ("导出失败", dict(assemble_error=RuntimeError("导出异常")), RuntimeError, None),
            ("写入分片失败", dict(write_error=OSError("写入分片异常")), OSError, None),
            ("暂存回读不一致", dict(bundle_value={"manifest.json": {"v": "other"}}),
             ValueError, None),
            ("部署分片校验失败", dict(dist_values={"manifest.json": {"v": "wrong"}}),
             ValueError, None),
            ("构建命令失败",
             dict(build_error=subprocess.CalledProcessError(2, ["vite", "build"])),
             subprocess.CalledProcessError, None),
            ("缺少正式构建产物", dict(build_noop=True), ValueError, None),
        ]
        for index, (label, options, error_type, expected_return) in enumerate(fault_cases):
            with self.subTest(label=label):
                sandbox_root = self.root / f"case{index}"
                with publish_sandbox(sandbox_root, **options) as env:
                    before = env.target_state()
                    if error_type is None:
                        result = sync._publish(env.stage, env.engine)
                        self.assertEqual(result, expected_return)
                    else:
                        with self.assertRaises(error_type):
                            sync._publish(env.stage, env.engine)
                    self.assertEqual(env.commit_calls, [])
                    self.assertFalse(env.journal.exists())
                    self.assertEqual(env.target_state(), before)
                    if label == "核验失败":
                        self.assertEqual(env.subprocess_calls, [])
                    if label == "部署分片校验失败":
                        self.assertEqual(len(env.subprocess_calls), 3)

    def test_publish_exchange_failure_rolls_back_all_paths_by_bytes(self) -> None:
        for position in (1, 4, 8):
            with self.subTest(fault_at=position):
                with publish_sandbox(
                    self.root / f"exchange{position}",
                    real_commit=True, extract_state_exists=False,
                    exchange_fault_at=position,
                ) as env:
                    before = env.target_state()
                    with self.assertRaisesRegex(OSError, "注入交换故障"):
                        sync._publish(env.stage, env.engine)
                    self.assertTrue(env.exchange_faulted[0])
                    self.assertEqual(len(env.commit_calls), 1)
                    self.assertEqual(env.exchange_calls[0], (env.stage / "companies.json",
                                                             env.targets / "companies.json"))
                    self.assertFalse(env.journal.exists())
                    self.assertEqual(env.target_state(), before)
                    # 逆序回退后暂存区仍保留新版内容，可用于重新同步。
                    self.assertEqual((env.stage / "companies.json").read_text(encoding="utf-8"),
                                     '{"new":"config"}\n')
                    self.assertEqual((env.stage / "plans/new.json").read_text(encoding="utf-8"),
                                     '{"new":"plan"}\n')

    def test_publish_success_commits_all_paths_and_clears_journal(self) -> None:
        with publish_sandbox(
            self.root / "success", real_commit=True, extract_state_exists=True,
        ) as env:
            self.assertEqual(sync._publish(env.stage, env.engine), 0)
            self.assertEqual(len(env.commit_calls), 1)
            self.assertEqual(len(env.commit_calls[0][0]), 9)
            self.assertFalse(env.journal.exists())
            self.assertEqual(load_json(env.targets / "companies.json"), {"new": "config"})
            self.assertEqual(load_json(env.targets / "reports.json"), {"new": "reports"})
            self.assertEqual(load_json(env.targets / "sections.json"), {"new": "sections"})
            self.assertEqual(sorted(p.name for p in (env.targets / "plans").iterdir()), ["new.json"])
            self.assertEqual(sorted(p.name for p in (env.targets / "ledgers").iterdir()), ["new.json"])
            self.assertEqual(load_json(env.targets / "webdata/manifest.json"), {"v": "new"})
            self.assertEqual((env.project / "web/dist/index.html").read_text(encoding="utf-8"),
                             "new dist")
            self.assertEqual((env.project / "饼多多.html").read_text(encoding="utf-8"), "new html")
            self.assertEqual(load_json(env.cache / "extract_state.json"), {"version": "new"})
            # 被交换出的旧版本保留在暂存区，供事务日志回退或排查。
            self.assertEqual(sorted(p.name for p in (env.stage / "plans").iterdir()), ["old.json"])
            self.assertEqual(load_json(env.stage / "companies.json"), {"old": "config"})

    def test_hard_interrupt_journal_recovery(self) -> None:
        for completed in (0, 1, 3, 4):
            with self.subTest(completed=completed):
                root = self.root / f"crash{completed}"
                s1 = root / "s1"; s1.mkdir(parents=True)
                s2 = root / "s2"; s2.mkdir()
                s3 = root / "s3"; s3.mkdir()
                s4 = root / "s4"; s4.mkdir()
                d1 = root / "d1"; d1.write_bytes(b"old-1")
                d2 = root / "d2"; d2.mkdir()
                (d2 / "old2.txt").write_bytes(b"old-2")
                d3 = root / "d3"; d3.write_bytes(b"old-3")
                d4 = root / "d4"
                (s1 / "new1.txt").write_bytes(b"new-1")
                (s2 / "new2.txt").write_bytes(b"new-2")
                (s3 / "new3.txt").write_bytes(b"new-3")
                (s4 / "new4.txt").write_bytes(b"new-4")
                pairs = [(s1, d1), (s2, d2), (s3, d3), (s4, d4)]
                journal = root / "publish.json"
                changes = [
                    dict(source=str(src), target=str(dest), exists=dest.exists(),
                         inode=src.stat().st_ino)
                    for src, dest in pairs
                ]
                save_json(journal, changes)
                # 模拟进程在完成前 completed 个路径操作后硬中断。
                for entry in changes[:completed]:
                    src, dest = Path(entry["source"]), Path(entry["target"])
                    if entry["exists"]:
                        publish._exchange(src, dest)
                    else:
                        os.replace(src, dest)
                self.assertTrue(journal.exists())
                publish.recover(journal)
                self.assertFalse(journal.exists())
                self.assertEqual(d1.read_bytes(), b"old-1")
                self.assertEqual(sorted(p.name for p in d2.iterdir()), ["old2.txt"])
                self.assertEqual((d2 / "old2.txt").read_bytes(), b"old-2")
                self.assertEqual(d3.read_bytes(), b"old-3")
                self.assertFalse(d4.exists())
                self.assertEqual(sorted(p.name for p in s1.iterdir()), ["new1.txt"])
                self.assertEqual(sorted(p.name for p in s2.iterdir()), ["new2.txt"])
                self.assertEqual(sorted(p.name for p in s3.iterdir()), ["new3.txt"])
                self.assertEqual(sorted(p.name for p in s4.iterdir()), ["new4.txt"])

        # 事务日志未清理前禁止覆盖提交；恢复后可以重新提交。
        with publish_sandbox(self.root / "retry", real_commit=True) as env:
            save_json(env.cache / "publish.json", [])
            with self.assertRaisesRegex(RuntimeError, "有待回退的发布"):
                publish.commit_paths([], env.cache / "publish.json")
            self.assertTrue((env.cache / "publish.json").exists())
            publish.recover(env.cache / "publish.json")
            self.assertFalse((env.cache / "publish.json").exists())

        # 无事务日志时 recover 为幂等空操作。
        missing = self.root / "missing.json"
        publish.recover(missing)
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
