"""Resolve CNINFO A-share reports and cache the PDFs; no credentials required."""
import argparse
import html
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import fitz
import requests

from .common import CACHE, CONFIG, MANIFEST, digest, pdf_path, save_json

HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.cninfo.com.cn/"}
QUERY = "https://www.cninfo.com.cn/new/hisAnnouncement/query"


def retry(fn):
    for attempt in range(3):
        try:
            return fn()
        except (requests.RequestException, OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def discover(company):
    code, name, org = company
    title_pattern = re.compile(
        rf"(?:(?:[^：:]*股份有限公司|{re.escape(name)})[：:]?)?\s*(20\d{{2}})\s*"
        r"年(?:度|年度)报告(?:全文)?(?:[（(](?:更新前|更新后|修订版|更正版|修订稿|更新版)[)）])?"
    )
    form = dict(stock=f"{code},{org}", column="szse" if code.startswith("0") else "sse",
                tabName="fulltext", pageSize=30, searchkey="年度报告",
                seDate=f"{CONFIG['first_year']+1}-01-01~{CONFIG['disclosures_until']}")
    rows = {}
    page = 1
    while True:
        def fetch():
            response = requests.post(QUERY, headers=HEADERS, data=dict(form, pageNum=page), timeout=(15, 50))
            response.raise_for_status()
            return response.json()
        result = retry(fetch)
        for item in result["announcements"] or []:
            title = html.unescape(re.sub("<[^>]*>", "", item["announcementTitle"])).strip()
            match = title_pattern.fullmatch(title)
            if not match or item["secCode"] != code or item["orgId"] != org:
                continue
            year = int(match[1])
            if not CONFIG["first_year"] <= year <= CONFIG["last_year"]:
                continue
            path = item["adjunctUrl"]
            if not re.fullmatch(r"finalpage/[\d-]+/\d+\.pdf", path, re.I):
                raise ValueError(f"Unexpected PDF path: {path}")
            key = str(item["announcementId"])
            date = datetime.fromtimestamp(item["announcementTime"]/1000, timezone(timedelta(hours=8)))
            rows[key] = dict(code=code, company=name, year=year, title=title, announcement_id=key,
                             disclosure_date=str(date.date()), url="https://static.cninfo.com.cn/" + path)
        if not result["hasMore"]:
            break
        page += 1
    return list(rows.values())


def cache_report(row):
    path = pdf_path(row)
    checkpoint = path.with_suffix(".json")
    try:
        if path.exists() and checkpoint.exists():
            try:
                saved = json.loads(checkpoint.read_text())
            except ValueError:
                saved = {}
            if (saved.get("url") == row["url"] and digest(path) == saved.get("sha256")
                    and row.get("sha256", saved["sha256"]) == saved["sha256"]):
                return dict(row, pages=saved["pages"], sha256=saved["sha256"])
        path.parent.mkdir(parents=True, exist_ok=True)
        def download():
            tmp = None
            try:
                with requests.get(row["url"], headers=HEADERS, stream=True, timeout=(15, 90)) as response:
                    response.raise_for_status()
                    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
                        tmp = f.name
                        for chunk in response.iter_content(131072):
                            f.write(chunk)
                with open(tmp, "rb") as fh:
                    if fh.read(5) != b"%PDF-":
                        raise ValueError("attachment is not a PDF")
                with fitz.open(tmp) as doc:
                    pages = len(doc)
                    front = re.sub(r"\s+", "", "".join(doc[i].get_text() for i in range(min(6, pages))))
                    if pages < 10 or str(row["year"]) not in front or not any(v in front for v in (row["code"], row["company"])):
                        raise ValueError("年报封面身份或报告期需人工核对")
                if row.get("sha256") and digest(Path(tmp)) != row["sha256"]:
                    raise ValueError("附件内容与锁定的 SHA-256 不一致，请核查公告版本")
                os.replace(tmp, path)
                return pages
            finally:
                if tmp and os.path.exists(tmp):
                    os.unlink(tmp)
        pages = retry(download)
        saved = dict(row, pages=pages, sha256=digest(path))
        save_json(checkpoint, saved)
        return saved
    except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
        return dict(row, error=str(exc))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--locked", action="store_true", help="use the frozen public PDF links and hashes")
    mode.add_argument("--refresh", action="store_true", help="requery the announcement catalogue")
    args = parser.parse_args()
    records, errors = [], {}
    companies = CONFIG["companies"]
    if args.locked:
        records = json.loads(MANIFEST.read_text())["reports"]
        for row in records:
            if not (re.fullmatch(r"https://static\.cninfo\.com\.cn/finalpage/[\d-]+/\d+\.pdf", row["url"], re.I)
                    and re.fullmatch(r"\d+", row["announcement_id"]) and re.fullmatch(r"[0-9a-f]{64}", row.get("sha256", ""))):
                raise ValueError("锁定清单缺少有效的来源、版本或文件哈希")
        companies = []
    for company in companies:
        code = company[0]
        catalog = CACHE / "catalog" / f"{code}-{CONFIG['first_year']}-{CONFIG['last_year']}-{CONFIG['disclosures_until']}.json"
        try:
            rows = json.loads(catalog.read_text()) if catalog.exists() and not args.refresh else discover(company)
            save_json(catalog, rows)
            records.extend(rows)
            print(company[1], len(rows), flush=True)
        except (OSError, ValueError, KeyError, requests.RequestException) as exc:
            errors[code] = str(exc)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(cache_report, records))
    results.sort(key=lambda r: (r["code"], r["year"], r["disclosure_date"], r["announcement_id"]))
    covered = {(r["code"], r["year"]) for r in results if "error" not in r}
    missing = sorted((c[0], y) for c in CONFIG["companies"] for y in range(CONFIG["first_year"], CONFIG["last_year"]+1) if (c[0], y) not in covered)
    print("有效公司年度", len(covered), "缺失", missing, "查询异常", errors, flush=True)
    for r in results:
        if "error" in r:
            print(r["company"], r["year"], r["error"], file=sys.stderr)
    failed = bool(missing or errors or any("error" in r for r in results))
    if not args.locked:
        target = CACHE / "incomplete-manifest.json" if failed else MANIFEST
        save_json(target, {"as_of": CONFIG["disclosures_until"], "reports": results, "query_errors": errors})
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
