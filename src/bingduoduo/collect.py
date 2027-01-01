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
import unicodedata
from email.utils import parsedate_to_datetime
from concurrent.futures import Future, ThreadPoolExecutor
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
    ROOT,
    CompanyConfig,
    ProjectConfig,
    compute_sha256,
    load_config,
    load_json,
    load_manifest,
    normalize_text,
    pdf_path_for,
    save_json,
)

HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.cninfo.com.cn/"}
CNINFO_QUERY_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
SHANGHAI_TZ = timezone(timedelta(hours=8))
COLLECT_VERSION = "9"  # 目录检索和 PDF 身份校验共同使用的断点版本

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


class _EmptyPage(ValueError):
    """上一页明确还有更多公告，但本页临时返回空列表。"""


def _retry(fn: Callable[[], T], attempts: int = 3, *, sleep: Callable[[float], None] = time.sleep,
           jitter: Callable[[], float] = random.random, now: Callable[[], float] = time.time) -> T:
    """只重试瞬态传输故障和分页空列表。"""
    for attempt in range(attempts):
        delay = 0.0
        try:
            return fn()
        except _EmptyPage:
            if attempt + 1 == attempts:
                raise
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


def _announcements(company: CompanyConfig, cfg: ProjectConfig, keyword: str,
                   max_pages: int) -> list[dict[str, Any]]:
    form = {
        "stock": f"{company.code},{company.org_id}",
        "column": "szse" if company.exchange == "bse" else company.exchange,
        "tabName": "fulltext",
        "pageSize": 30,
        "searchkey": keyword,
        "seDate": f"{cfg.first_year + 1}-01-01~{cfg.disclosures_until}",
    }

    announcements = []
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
            result = resp.json()
            if not isinstance(result, dict) or not isinstance(result.get("hasMore"), bool):
                raise ValueError("巨潮分页响应格式异常")
            if page > 1 and "announcements" in result and result["announcements"] in ([], None):
                raise _EmptyPage(f"巨潮第 {page} 页返回空数据")
            return result

        result = _retry(fetch)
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
        announcements.extend(items)
        if not result["hasMore"]:
            return announcements
        page += 1
    raise ValueError("巨潮查询超过分页上限")


def discover_reports(company: CompanyConfig, cfg: ProjectConfig, *, max_pages: int = 100) -> list[dict[str, Any]]:
    """查询年报公告。巨潮对「年报」和「年度报告」的检索结果并不等价。"""
    title_pattern = re.compile(
        rf"(?:{company.code}_)?(?:(?:[\u4e00-\u9fffA-Za-z（）()·]+有限公司|[\u4e00-\u9fffA-Za-z*]{{2,8}}|{re.escape(company.name)})[：:_]?)?"
        r"(?:公司)?\s*(20\d{2})\s*年_?(?:年?度报告?|年报(?:报告)?)(?:(?:[（(]|_\s*)?(?:全文|挂网版)[)）]?)?(?:[（(](?:更新前|更新后|修订版|更正版|修订稿|更新版|更正后)[)）])?(?:20\d{6})?"
    )
    short = rf"(?:{company.code}_)?{re.escape(company.name)}[：:_]?\s*年报"
    rows: dict[str, dict[str, Any]] = {}
    supplement = False
    summaries: set[int] = set()
    for keyword in ("年度报告", "年报", "年度报"):
        missing_summary = not (summaries <= {r["year"] for r in rows.values()})
        if keyword == "年报" and not supplement and not missing_summary:
            break
        if keyword == "年度报" and not missing_summary:
            break
        for item in _announcements(company, cfg, keyword, max_pages):
            title = html.unescape(re.sub(r"<[^>]*>", "", item["announcementTitle"])).strip()
            # 全文可能只写「年报」，首次检索仅命中同年的「年度报告摘要」。
            summary = re.search(r"(20\d{2})\s*年.*年度报告摘要", title)
            if summary:
                year = int(summary[1])
                if year in cfg.years and not company.pre_listing(year):
                    summaries.add(year)
            match = title_pattern.fullmatch(title)
            if match and re.search(r"摘要|英文|半年报|季报|更正|取消|审计|独董|独立董事|港股|境外|[HhＨｈ]股", title[:match.start(1)]):
                continue
            if not match and not re.fullmatch(short + "(?:摘要)?", title):
                continue
            if item["secCode"] != company.code or item["orgId"] != company.org_id:
                continue
            disclosure_dt = datetime.fromtimestamp(item["announcementTime"] / 1000, SHANGHAI_TZ)
            if match:
                year = int(match.group(1))
            else:
                supplement = True
                if title.endswith("摘要") or disclosure_dt.month > 6:
                    continue
                year = disclosure_dt.year - 1
            if company.pre_listing(year) or not (cfg.first_year <= year <= cfg.last_year):
                continue
            adjunct_url = item["adjunctUrl"]
            if not re.fullmatch(r"finalpage/[\d-]+/\d+\.pdf", adjunct_url, re.IGNORECASE):
                raise ValueError(f"异常 PDF 路径格式：{adjunct_url}")

            announcement_id = str(item["announcementId"])
            if not announcement_id.isascii() or not announcement_id.isdigit():
                raise ValueError("巨潮公告 ID 格式异常")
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
    return list(rows.values())


class IdentityError(ValueError):
    """未锁定的同年度候选可在其他全文通过时排除。"""


# 仅登记已逐份查看封面图像的原件。哈希、公告、封面与两处独立文字证据缺一不可。
# 其中含 former_name 的复核项仅用于曾用名身份核验（文字层完整，不标 text_issue）；其余对应文字层编码异常原件。
_RAW_IDENTITY_REVIEWS = load_json(ROOT / "config/pdf_identity_reviews.json")
for _sha, _review in _RAW_IDENTITY_REVIEWS.items():
    if "sha256" in _review and _review["sha256"] != _sha:
        raise ValueError(f"身份复核记录键与 sha256 字段不一致：{_sha}")
IDENTITY_REVIEWS = {
    sha: review for sha, review in _RAW_IDENTITY_REVIEWS.items() if not review.get("former_name")
}
FORMER_NAME_REVIEWS = {
    sha: review for sha, review in _RAW_IDENTITY_REVIEWS.items() if review.get("former_name")
}
TEXT_ISSUE = "年报管理层讨论与分析文字层编码异常，未抽取经营计划，相关跨年对账需人工复核"
_CN_DIGITS = str.maketrans("〇零一二三四五六七八九", "00123456789")


def check_review(doc: fitz.Document, row: dict[str, Any], review: dict[str, Any], *, file_sha: str = "") -> None:
    year, issuer = row["year"], review["issuer"]
    former_name = review.get("former_name")
    if former_name is not None:
        former_short = review.get("former_short_name")
        expected_sha = review.get("sha256")
        code_page = review.get("code_page")
        note = review.get("note")
        actual_sha = file_sha or row.get("sha256", "")
        if (not isinstance(former_name, str) or not former_name.strip()
                or not isinstance(former_short, str) or not former_short.strip()
                or not isinstance(note, str) or not note.strip()
                or not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha)
                or actual_sha != expected_sha
                or (row.get("sha256") and row["sha256"] != expected_sha)
                or any(row[k] != review[k] for k in ("company", "code", "year"))
                or row["announcement_id"] not in review["announcement_ids"]
                or issuer != former_name
                or len(doc) < 10 or len(doc) != review["pages"]
                or review["cover_page"] != 1
                or review["cover"] != f"{former_name} {year}年年度报告 {row['code']}"
                or not isinstance(code_page, int) or isinstance(code_page, bool)
                or not 1 <= code_page <= min(20, len(doc))
                or not 1 < review["header_page"] <= min(20, len(doc))
                or not 1 <= review["statement_page"] <= len(doc)
                or review.get("statement_type") != "审计意见"):
            raise ValueError("曾用名原件与身份复核记录不符")
        cover_text = normalize_text(doc[0].get_text())
        header_text = normalize_text(doc[review["header_page"] - 1].get_text())
        code_text = normalize_text(doc[code_page - 1].get_text())
        statement_text = normalize_text(doc[review["statement_page"] - 1].get_text())
        norm_former = normalize_text(former_name)
        norm_short = normalize_text(former_short)
        code = normalize_text(row["code"])
        if (f"{norm_former}{year}年年度报告" not in cover_text
                or f"{norm_former}{year}年年度报告" not in header_text):
            raise ValueError("曾用名复核记录缺少封面或页眉曾用名及报告年份佐证")
        if (f"股票代码{code}" not in code_text
                or norm_short not in code_text
                or norm_former not in code_text):
            raise ValueError("曾用名复核记录缺少股票代码或曾用名公司简介佐证")
        audit_pattern = re.compile(
            rf"我们审计了{re.escape(norm_former)}[（(]以下简称[“\"']?{re.escape(norm_short)}(?:公司)?[”\"']?[)）]财务报表"
        )
        if (not audit_pattern.search(statement_text)
                or f"{year}年12月31日的合并及母公司资产负债表" not in statement_text):
            raise ValueError("曾用名复核记录缺少审计意见曾用名及会计期佐证")
        return
    # 部分封面仅列品牌、年份和代码，另核对签字审计意见中的法定全称和会计期。
    audit = review.get("statement_type") == "审计意见"
    cover = (f"{row['company']} {year}年度报告 股票代码 {row['code']}" if audit
             else f"{issuer} {year}年年度报告 {row['code']}")
    if (any(row[k] != review[k] for k in ("company", "code", "year"))
            or row["announcement_id"] not in review["announcement_ids"]
            or len(doc) < 10 or len(doc) != review["pages"] or (not audit and row["company"] not in issuer)
            or review["cover_page"] != 1
            or review["cover"] != cover
            or not 1 < review["header_page"] <= min(20, len(doc))
            or not 1 <= review["statement_page"] <= len(doc)):
        raise ValueError("原件与封面复核记录不符")
    header = normalize_text(doc[review["header_page"] - 1].get_text())
    statement = normalize_text(doc[review["statement_page"] - 1].get_text())
    if audit:
        front = normalize_text(doc[0].get_text())
        if (f"{year}年度报告股票代码{row['code']}" not in front
                or f"我们审计了{issuer}（以下简称{row['company']}公司）财务报表" not in statement
                or f"{year}年12月31日的合并及母公司资产负债表" not in statement):
            raise ValueError("封面复核记录缺少股票代码或审计意见佐证")
    elif f"{issuer}已审财务报表{year}年度" not in statement:
        raise ValueError("封面复核记录缺少年报页眉或已审财务报表佐证")
    if f"{row['company']}{year}年年度报告" not in header:
        raise ValueError("封面复核记录缺少年报页眉或已审财务报表佐证")


def _check_identity(doc: fitz.Document, row: dict[str, Any], *, file_sha: str = "") -> int:
    """复核原件只接受实算文件哈希。普通年报后移到公司简介时须同页出现代码和简称。"""
    if file_sha in IDENTITY_REVIEWS:
        check_review(doc, row, IDENTITY_REVIEWS[file_sha], file_sha=file_sha)
        return len(doc)
    if "text_issue" in row:
        raise ValueError("文字层异常原件缺少对应哈希的封面复核记录")
    if file_sha in FORMER_NAME_REVIEWS:
        check_review(doc, row, FORMER_NAME_REVIEWS[file_sha], file_sha=file_sha)
        return len(doc)
    front = [unicodedata.normalize("NFKC", re.sub(r"\s+", "", doc[i].get_text())) for i in range(min(6, len(doc)))]
    text = "".join(front)
    year = str(row["year"])
    annual = re.search(
        r"(20\d{2}|二[〇零][一二三四五六七八九][〇零一二三四五六七八九])年(?:年?度报告|年?报)",
        text,
    )
    title = row.get("title", "")
    inferred = title.endswith("年报") and not re.search(r"20\d{2}\s*年", title)
    valid_year = annual.group(1).translate(_CN_DIGITS) == year if annual else not inferred and year in text
    if (annual and re.match(r"[（(]?(?:摘要|英文)", text[annual.end():])
            or "本年度报告摘要来自年度报告全文" in text):
        valid_year = False
    # 纯图片封面可能导致前 6 页缺报告年份，补检主要会计数据/非经常性损益表首列年份。
    if not valid_year and not annual and not inferred and front and not front[0]:
        prev_year = str(row["year"] - 1)
        table_year = re.compile(rf"(?:主要会计数据|非经常性损益).{{0,120}}{year}年(?:金额)?{prev_year}年")
        for i in range(6, min(15, len(doc))):
            page = unicodedata.normalize("NFKC", re.sub(r"\s+", "", doc[i].get_text()))
            if "本年度报告摘要来自年度报告全文" in page:
                break
            if table_year.search(page):
                valid_year = True
                break
    code = unicodedata.normalize("NFKC", row["code"])
    name = unicodedata.normalize("NFKC", row["company"])
    identity = not inferred and (code in text or name in text)
    if not identity:
        for i in range(min(20, len(doc))):
            page = front[i] if i < len(front) else unicodedata.normalize("NFKC", re.sub(r"\s+", "", doc[i].get_text()))
            if code in page and name in page:
                identity = True
                break
    if len(doc) < 10 or not valid_year or not identity:
        raise IdentityError("年报封面公司身份或报告年份异常，请人工核对")
    return len(doc)


def fetch_pdf(url: str) -> bytes:
    """同步预取只在下载槽读取网络字节，原件落盘和身份校验留给主线程。"""
    def fetch() -> bytes:
        PDF_LIMIT.wait()
        with requests.get(url, headers=HEADERS, stream=True, timeout=(15, 90)) as resp:
            resp.raise_for_status()
            return b"".join(resp.iter_content(131072))

    with DOWNLOAD_SLOTS:
        return _retry(fetch)


def cache_report(row: dict[str, Any], downloaded: Future[bytes] | None = None) -> dict[str, Any]:
    """校验本地缓存或下载单份年报 PDF，并写入校验元数据。"""
    rid = row["announcement_id"]
    if not re.fullmatch("[0-9]+", rid):
        raise ValueError("公告 ID 格式异常")
    with _PDF_LOCKS[hash(rid) % len(_PDF_LOCKS)]:
        return _cache_report(row, downloaded)


def _cache_report(row: dict[str, Any], downloaded: Future[bytes] | None = None) -> dict[str, Any]:
    path = pdf_path_for(row["announcement_id"])
    checkpoint = path.with_suffix(".json")

    def verify_file(file: Path, sha: str) -> dict[str, Any]:
        with fitz.open(file) as doc:
            result = dict(row, pages=_check_identity(doc, row, file_sha=sha), sha256=sha)
            if sha in IDENTITY_REVIEWS:
                result["text_issue"] = TEXT_ISSUE
            return result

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
                return verify_file(path, saved["sha256"])

        path.parent.mkdir(parents=True, exist_ok=True)

        def download() -> dict[str, Any]:
            tmp_name: str | None = None
            try:
                content = downloaded.result() if downloaded else fetch_pdf(row["url"])
                with NamedTemporaryFile(dir=path.parent, delete=False) as tmp_file:
                    tmp_name = tmp_file.name
                    tmp_file.write(content)

                with open(tmp_name, "rb") as fh:
                    if fh.read(5) != b"%PDF-":
                        raise ValueError("下载附件不是有效 PDF 文件")

                sha = compute_sha256(Path(tmp_name))
                if expected_sha and sha != expected_sha:
                    raise ValueError("附件内容与锁定 SHA-256 不一致，请核查公告版本")

                result = verify_file(Path(tmp_name), sha)
                os.replace(tmp_name, path)
                tmp_name = None
                return result
            finally:
                if tmp_name and os.path.exists(tmp_name):
                    os.unlink(tmp_name)

        saved = download()
        save_json(checkpoint, saved)
        return saved
    except IdentityError as exc:
        return {**row, "error": str(exc), "identity_rejected": True}
    except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
        return {**row, "error": str(exc)}


def select_reports(results: list[dict[str, Any]], locked_ids: set[str]) -> list[dict[str, Any]]:
    """保留锁定版本与不同哈希的修订版。只允许未锁定的身份不符候选让位于合格全文。"""
    valid = {(r["code"], r["year"]) for r in results if "error" not in r}
    seen = set()
    selected = []
    for row in sorted(results, key=lambda r: (
        r["announcement_id"] in locked_ids, "更新前" not in r.get("title", ""),
        r["disclosure_date"], r["announcement_id"]
    ), reverse=True):
        pair = row["code"], row["year"]
        key = (*pair, row.get("sha256"))
        if row["announcement_id"] not in locked_ids:
            if row.get("identity_rejected") and pair in valid:
                print(f"排除身份不符候选 {row['announcement_id']}，同年已有合格全文")
                continue
            if "error" not in row and key in seen:
                continue
        if "error" not in row:
            seen.add(key)
        selected.append(row)
    return sorted(selected, key=lambda r: (r["code"], r["year"], r["disclosure_date"], r["announcement_id"]))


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
                / f"{company.code}-{cfg.first_year}-{cfg.last_year}-{cfg.disclosures_until}-v{COLLECT_VERSION}.json"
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

    results = select_reports(results, set(locks))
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
