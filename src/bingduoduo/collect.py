"""从巨潮资讯（CNINFO）发现并缓存 A 股年报 PDF 原件（无需 API 密钥）。"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import time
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


def _retry(fn: Callable[[], T], attempts: int = 3) -> T:
    """指数退避重试网络或短暂 IO 异常。"""
    for attempt in range(attempts):
        try:
            return fn()
        except (requests.RequestException, OSError, ValueError):
            if attempt == attempts - 1:
                raise
            time.sleep(2**attempt)
    raise RuntimeError("unreachable")


def discover_reports(company: CompanyConfig, cfg: ProjectConfig) -> list[dict[str, Any]]:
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
    while True:
        def fetch(page: int = page) -> dict[str, Any]:
            resp = requests.post(
                CNINFO_QUERY_URL,
                headers=HEADERS,
                data={**form, "pageNum": page},
                timeout=(15, 50),
            )
            resp.raise_for_status()
            return resp.json()

        result = _retry(fetch)
        for item in result.get("announcements") or []:
            title = html.unescape(re.sub(r"<[^>]*>", "", item["announcementTitle"])).strip()
            match = title_pattern.fullmatch(title)
            if not match or item["secCode"] != company.code or item["orgId"] != company.org_id:
                continue
            year = int(match.group(1))
            if not (cfg.first_year <= year <= cfg.last_year):
                continue
            adjunct_url = item["adjunctUrl"]
            if not re.fullmatch(r"finalpage/[\d-]+/\d+\.pdf", adjunct_url, re.IGNORECASE):
                raise ValueError(f"异常 PDF 路径格式：{adjunct_url}")

            announcement_id = str(item["announcementId"])
            if not announcement_id.isascii() or not announcement_id.isdigit():
                raise ValueError("巨潮公告 ID 格式异常")
            disclosure_dt = datetime.fromtimestamp(item["announcementTime"] / 1000, SHANGHAI_TZ)
            rows[announcement_id] = {
                "code": company.code,
                "company": company.name,
                "year": year,
                "title": title,
                "announcement_id": announcement_id,
                "disclosure_date": str(disclosure_dt.date()),
                "url": f"https://static.cninfo.com.cn/{adjunct_url}",
            }

        if not result.get("hasMore"):
            break
        page += 1

    return list(rows.values())


def cache_report(row: dict[str, Any]) -> dict[str, Any]:
    """校验本地缓存或下载单份年报 PDF，并写入校验元数据。"""
    path = pdf_path_for(row["announcement_id"])
    checkpoint = path.with_suffix(".json")
    try:
        if path.exists() and checkpoint.exists():
            try:
                saved = json.loads(checkpoint.read_text(encoding="utf-8"))
            except ValueError:
                saved = {}
            expected_sha = row.get("sha256", saved.get("sha256"))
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

                if row.get("sha256") and compute_sha256(Path(tmp_name)) != row["sha256"]:
                    raise ValueError("附件内容与锁定 SHA-256 不一致，请核查公告版本")

                os.replace(tmp_name, path)
                tmp_name = None
                return pages
            finally:
                if tmp_name and os.path.exists(tmp_name):
                    os.unlink(tmp_name)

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

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(cache_report, records))

    results.sort(key=lambda r: (r["code"], r["year"], r["disclosure_date"], r["announcement_id"]))
    covered = {(r["code"], r["year"]) for r in results if "error" not in r}
    missing = sorted(
        (c.code, year)
        for c in cfg.companies
        for year in cfg.years
        if (c.code, year) not in covered
    )
    print(f"有效公司年度: {len(covered)} | 缺失: {missing} | 查询异常: {errors}", flush=True)

    for row in results:
        if "error" in row:
            print(f"[ERROR] {row['company']} {row['year']}: {row['error']}", file=sys.stderr)

    failed = bool(missing or errors or any("error" in r for r in results))
    if not locked:
        target = CACHE_DIR / "incomplete-manifest.json" if failed else MANIFEST_PATH
        save_json(target, {"as_of": cfg.disclosures_until, "reports": results, "query_errors": errors})

    return int(failed)


def lookup_company(code: str, industry: str, cap_tier: str, market: str = "A股") -> CompanyConfig:
    """精确匹配在市 A 股，并从公告所属板块核对交易所。"""
    if not re.fullmatch("[0-9]{6}", code) or market != "A股":
        raise ValueError("仅支持六位 A 股代码")

    def query(url: str, form: dict[str, Any]) -> Any:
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
    return CompanyConfig(code, item["zwjc"].strip(), org, exchange, industry.strip(), market, cap_tier)
