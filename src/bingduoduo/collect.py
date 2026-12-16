"""从巨潮资讯（CNINFO）发现并缓存 A 股年报 PDF 原件（无需 API 密钥）。"""

from __future__ import annotations

import html
import json
import os
import random
import re
import sys
import threading
import time
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Callable, TypeVar

import fitz
import requests

from .config import (
    CACHE_DIR,
    CATALOG_CACHE_DIR,
    MANIFEST_PATH,
    CompanyConfig,
    ProjectConfig,
    compute_sha256,
    load_config,
    load_manifest,
    pdf_path_for,
    save_json,
)

HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.cninfo.com.cn/"}
CNINFO_QUERY_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
SHANGHAI_TZ = timezone(timedelta(hours=8))

T = TypeVar("T")


class RateLimiter:
    """按实际启动时间限速，避免排队线程在唤醒时集中发出请求。"""

    def __init__(self, interval: float = 1.0, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.clock, self.sleep, self.interval = clock, sleep, interval
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self) -> None:
        with self.lock:
            delay = self.next_at - self.clock()
            if delay > 0:
                self.sleep(delay)
            self.next_at = self.clock() + self.interval


QUERY_LIMIT = RateLimiter()
PDF_LIMIT = RateLimiter()
DOWNLOAD_SLOTS = threading.BoundedSemaphore(2)
_PDF_LOCKS = [threading.Lock() for _ in range(64)]


def _retry_after(value: str, now: Callable[[], float]) -> float:
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - now())
    except (ValueError, TypeError, OverflowError):
        return 0.0


def _retry(fn: Callable[[], T], attempts: int = 3, *, sleep: Callable[[float], None] = time.sleep,
           jitter: Callable[[], float] = random.random, now: Callable[[], float] = time.time) -> T:
    """只重试瞬态传输故障。证书、协议、业务校验和本地文件错误立即上报。"""
    for attempt in range(attempts):
        delay = 0.0
        try:
            return fn()
        except requests.RequestException as exc:
            if attempt + 1 == attempts:
                raise
            if isinstance(exc, requests.HTTPError):
                resp = exc.response
                if resp is None or not (resp.status_code in (408, 429) or 500 <= resp.status_code < 600):
                    raise
                delay = _retry_after(resp.headers.get("Retry-After", "").strip(), now)
            elif isinstance(exc, requests.exceptions.SSLError):
                if not re.search(r"EOF|reset|timed out|broken pipe", str(exc), re.I):
                    raise
            elif not isinstance(exc, (requests.ConnectionError, requests.Timeout,
                                      requests.exceptions.ChunkedEncodingError)):
                raise
        sleep(max(delay, 2**attempt * (1 + jitter())))
    raise ValueError("尝试次数必须为正")


def discover_reports(company: CompanyConfig, cfg: ProjectConfig, *, max_pages: int = 100) -> list[dict[str, Any]]:
    """查询单家公司在配置年份区间内的全部公开年报公告记录。"""
    title_pattern = re.compile(
        rf"(?:{company.code}_)?(?:(?:[^：:]*股份有限公司|[\u4e00-\u9fffA-Za-z*]{{2,8}}|{re.escape(company.name)})[：:_]?)?"
        r"\s*(20\d{2})\s*年_?年?度报告(?:全文)?(?:[（(](?:更新前|更新后|修订版|更正版|修订稿|更新版|更正后)[)）])?"
    )
    form = {
        "stock": f"{company.code},{company.org_id}",
        "column": "szse" if company.exchange == "bse" else company.exchange,
        "tabName": "fulltext",
        "pageSize": 30,
        "searchkey": "年度报告",
        "seDate": f"{cfg.first_year + 1}-01-01~{cfg.disclosures_until}",
    }

    rows: dict[str, dict[str, Any]] = {}
    page = 1
    seen: set[str] = set()
    while page <= max_pages:
        def fetch(page: int = page) -> dict[str, Any]:
            QUERY_LIMIT.wait()
            resp = requests.post(
                CNINFO_QUERY_URL,
                headers=HEADERS,
                data={**form, "pageNum": page},
                timeout=(15, 50),
            )
            resp.raise_for_status()
            return resp.json()

        result = _retry(fetch)
        if not isinstance(result, dict) or not isinstance(result.get("hasMore"), bool):
            raise ValueError("巨潮分页响应格式异常")
        items = result.get("announcements")
        if not items:
            if page == 1 and items == [] and result.get("totalAnnouncement") == 0 and not result["hasMore"]:
                return []
            raise ValueError(f"巨潮第 {page} 页返回空数据")
        if not isinstance(items, list):
            raise ValueError("公告列表格式异常")
        ids = {str(item["announcementId"]) for item in items}
        if ids <= seen:
            raise ValueError(f"巨潮第 {page} 页重复或停滞")
        seen.update(ids)
        for item in items:
            title = html.unescape(re.sub(r"<[^>]*>", "", item["announcementTitle"])).strip()
            match = title_pattern.fullmatch(title)
            if not match or item["secCode"] != company.code or item["orgId"] != company.org_id:
                continue
            year = int(match.group(1))
            if company.pre_listing(year) or not (cfg.first_year <= year <= cfg.last_year):
                continue
            adjunct_url = item["adjunctUrl"]
            if not re.fullmatch(r"finalpage/[\d-]+/\d+\.pdf", adjunct_url, re.IGNORECASE):
                raise ValueError(f"异常 PDF 路径格式：{adjunct_url}")

            announcement_id = str(item["announcementId"])
            if not announcement_id.isascii() or not announcement_id.isdigit():
                raise ValueError("巨潮公告 ID 格式异常")
            disclosure_dt = datetime.fromtimestamp(item["announcementTime"] / 1000, SHANGHAI_TZ)
            record = {
                "code": company.code,
                "company": company.name,
                "year": year,
                "title": title,
                "announcement_id": announcement_id,
                "disclosure_date": str(disclosure_dt.date()),
                "url": f"https://static.cninfo.com.cn/{adjunct_url}",
            }

            if rows.setdefault(announcement_id, record) != record:
                raise ValueError(f"公告 {announcement_id} 元数据冲突")
        if not result["hasMore"]:
            break
        page += 1
    else:
        raise ValueError("巨潮查询超过分页上限")

    return list(rows.values())


def cache_report(row: dict[str, Any]) -> dict[str, Any]:
    """校验本地缓存或下载单份年报 PDF，并写入校验元数据。"""
    rid = row["announcement_id"]
    if not re.fullmatch("[0-9]+", rid):
        raise ValueError("公告 ID 格式异常")
    with _PDF_LOCKS[hash(rid) % len(_PDF_LOCKS)]:
        return _cache_report(row)


def _cache_report(row: dict[str, Any]) -> dict[str, Any]:
    path = pdf_path_for(row["announcement_id"])
    checkpoint = path.with_suffix(".json")
    try:
        saved = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.exists() else {}
        expected_sha = row.get("sha256") or saved.get("sha256")
        if expected_sha and saved.get("sha256", expected_sha) != expected_sha:
            raise ValueError("同公告 ID 锁定 SHA-256 冲突")
        if path.exists():
            expected_sha = expected_sha or compute_sha256(path)
            if (
                saved.get("url") == row["url"]
                and saved.get("sha256")
                and compute_sha256(path) == saved["sha256"]
                and expected_sha == saved["sha256"]
            ):
                return {**row, "pages": saved["pages"], "sha256": saved["sha256"]}

        path.parent.mkdir(parents=True, exist_ok=True)

        def download() -> int:
            tmp_name: str | None = None
            try:
                PDF_LIMIT.wait()
                with requests.get(row["url"], headers=HEADERS, stream=True, timeout=(15, 90)) as resp:
                    resp.raise_for_status()
                    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp_file:
                        tmp_name = tmp_file.name
                        for chunk in resp.iter_content(131072):
                            tmp_file.write(chunk)

                with open(tmp_name, "rb") as fh:
                    if fh.read(5) != b"%PDF-":
                        raise ValueError("下载附件不是有效 PDF 文件")

                with fitz.open(tmp_name) as doc:
                    pages = len(doc)
                    front_text = re.sub(
                        r"\s+",
                        "",
                        "".join(doc[i].get_text() for i in range(min(6, pages))),
                    )
                    if (
                        pages < 10
                        or str(row["year"]) not in front_text
                        or not any(token in front_text for token in (row["code"], row["company"]))
                    ):
                        raise ValueError("年报封面公司身份或报告年份异常，请人工核对")

                if expected_sha and compute_sha256(Path(tmp_name)) != expected_sha:
                    raise ValueError("附件内容与锁定 SHA-256 不一致，请核查公告版本")

                os.replace(tmp_name, path)
                tmp_name = None
                return pages
            finally:
                if tmp_name and os.path.exists(tmp_name):
                    os.unlink(tmp_name)

        with DOWNLOAD_SLOTS:
            pages = _retry(download)
        saved = {**row, "pages": pages, "sha256": compute_sha256(path)}
        save_json(checkpoint, saved)
        return saved
    except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
        return {**row, "error": str(exc)}


def run_collect(locked: bool = False, refresh: bool = False) -> int:
    """执行年报采集或锁定清单复现，返回进程退出码。"""
    cfg = load_config()
    records: list[dict[str, Any]] = []
    errors: dict[str, str] = {}

    if locked:
        records = load_manifest()["reports"]
        for row in records:
            valid_url = re.fullmatch(
                r"https://static\.cninfo\.com\.cn/finalpage/[\d-]+/\d+\.pdf",
                row["url"],
                re.IGNORECASE,
            )
            valid_id = re.fullmatch(r"\d+", row["announcement_id"])
            valid_sha = re.fullmatch(r"[0-9a-f]{64}", row.get("sha256", ""))
            if not (valid_url and valid_id and valid_sha):
                raise ValueError("锁定清单缺少有效的来源地址、公告 ID 或 SHA-256 哈希")
    else:
        for company in cfg.companies:
            catalog_path = (
                CATALOG_CACHE_DIR
                / f"{company.code}-{cfg.first_year}-{cfg.last_year}-{cfg.disclosures_until}.json"
            )
            try:
                if catalog_path.exists() and not refresh:
                    rows = json.loads(catalog_path.read_text(encoding="utf-8"))
                else:
                    rows = discover_reports(company, cfg)
                save_json(catalog_path, rows)
                records.extend(rows)
                print(f"  {company.name}（{company.code}）: {len(rows)} 份年报", flush=True)
            except (OSError, ValueError, KeyError, requests.RequestException) as exc:
                errors[company.code] = str(exc)

    manifest = load_manifest() if MANIFEST_PATH.exists() else {}
    previous = manifest.get("reports", [])
    locks = {r["announcement_id"]: r for r in previous}
    if len(locks) != len(previous):
        raise ValueError("正式清单含重复公告 ID")
    unique: dict[str, dict[str, Any]] = {}
    for row in records:
        rid = row["announcement_id"]
        old = locks.get(rid)
        if old:
            if (old["code"], old["year"]) != (row["code"], row["year"]):
                raise ValueError(f"公告 {rid} 公司或年份冲突")
            row = {**row, "sha256": old["sha256"]}
        if unique.setdefault(rid, row) != row:
            raise ValueError(f"公告 {rid} 重复且元数据冲突")
    if not locked and locks.keys() - unique.keys():
        errors["清单"] = "查询缺少已锁定公告，拒绝覆盖"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(cache_report, unique.values()))

    results.sort(key=lambda r: (r["code"], r["year"], r["disclosure_date"], r["announcement_id"]))
    covered = {(r["code"], r["year"]) for r in results if "error" not in r}
    pending = {(r["code"], r["year"]) for r in manifest.get("coverage", []) if r["status"] == "未披露"}
    missing = sorted(
        (c.code, year)
        for c in cfg.companies
        for year in cfg.years
        if not c.pre_listing(year) and (c.code, year) not in covered and (c.code, year) not in pending
    )
    print(f"有效公司年度: {len(covered)} | 缺失: {missing} | 查询异常: {errors}", flush=True)

    for row in results:
        if "error" in row:
            print(f"[ERROR] {row['company']} {row['year']}: {row['error']}", file=sys.stderr)

    failed = bool(missing or errors or any("error" in r for r in results))
    if not locked:
        target = CACHE_DIR / "incomplete-manifest.json" if failed else MANIFEST_PATH
        updated = {**manifest, "as_of": cfg.disclosures_until, "reports": results, "query_errors": errors}
        if pending & covered:
            print("有新披露年度，请运行同步完成核验发布")
            target = CACHE_DIR / "incomplete-manifest.json"
            failed = True
        save_json(target, updated)

    return int(failed)


def lookup_company(code: str, market: str = "A股") -> CompanyConfig:
    """精确匹配在市 A 股，并从公告所属板块核对交易所。"""
    if not re.fullmatch("[0-9]{6}", code) or market != "A股":
        raise ValueError("仅支持六位 A 股代码")

    def query(url: str, form: dict[str, Any]) -> Any:
        QUERY_LIMIT.wait()
        response = requests.post(url, headers=HEADERS, data=form, timeout=(10, 30))
        response.raise_for_status()
        return response.json()

    hits = _retry(lambda: query("https://www.cninfo.com.cn/new/information/topSearch/query",
                                {"keyWord": code, "maxNum": 10}))
    exact = [x for x in hits if x["code"] == code and x["category"] == market
             and str(x["delisted"]).lower() == "false"]
    if len(exact) != 1:
        raise ValueError(f"巨潮未唯一匹配在市 A 股 {code}")
    item = exact[0]
    org = item["orgId"]
    exchange = "sse" if code.startswith("6") else "szse" if code.startswith(("0", "3")) else "bse"
    result = _retry(lambda: query(CNINFO_QUERY_URL, {
        "stock": f"{code},{org}", "column": "sse" if exchange == "sse" else "szse",
        "tabName": "fulltext", "pageNum": 1, "pageSize": 10,
    }))
    prefix = {"sse": "SH", "szse": "SZ", "bse": "BJ"}[exchange]
    if not any(x["secCode"] == code and x["orgId"] == org and
               (x.get("pageColumn") or "").startswith(prefix)
               for x in result.get("announcements") or []):
        raise ValueError(f"巨潮公告无法确认 {code} 的交易所和机构 ID")
    return CompanyConfig(code, item["zwjc"].strip(), org, exchange, market)
