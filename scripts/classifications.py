"""从缓存原件复核分类。仅更新时需要 xlrd，日常构建只读锁定快照。"""

from __future__ import annotations

import argparse
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import fitz
import xlrd

from bingduoduo.classifications import CAPCO, CSI, DIRECTORY, INDEXES, TIERS, digest, tree, validate_snapshot
from bingduoduo.config import CACHE_DIR, PILOT_PATH, compute_sha256, load_config, load_json, save_json

CACHE = CACHE_DIR / "classifications"
PDF_URL = "https://sp.capco.org.cn:82/file/202609/gwfile/2026shangbangupiaodaima.pdf"


def fetched_at(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")


def industry(codes: set[str]) -> dict[str, Any]:
    path = CACHE / "cap.pdf"
    rows = {}
    with fitz.open(path) as doc:
        version = doc[0].get_text().splitlines()[0].strip()
        for page in doc:
            for entry in re.split(r"(?m)(?=^[0-9]{6}$)", page.get_text()):
                if entry[:6] not in codes:
                    continue
                code, _, sector, *rest = entry.strip().splitlines()
                # 制造业两列次类位于门类和大类之间，名称可能跨行。
                pos = next(i for i, v in enumerate(rest) if re.fullmatch("[0-9]{2}", v))
                end = next((i for i, v in enumerate(rest) if re.fullmatch("[A-Z]{2}", v)), pos)
                if code in rows:
                    raise ValueError(f"行业代码重复 {code}")
                rows[code] = dict(sector_code=sector, sector_name="".join(rest[:end]).strip(),
                                  industry_code=rest[pos], industry_name="".join(rest[pos+1:]).strip(),
                                  source_page=page.number + 1)
    if codes - rows.keys():
        raise ValueError(f"中上协原件未定位 {codes - rows.keys()}，需人工复核")
    return dict(standard=CAPCO, source=dict(url=PDF_URL, sha256=compute_sha256(path)), version=version,
                as_of="2026-06-30", fetched_at=fetched_at(path), sectors=tree(list(rows.values())), mappings=rows)


def indexes(codes: set[str]) -> dict[str, Any]:
    source, members = {}, {}
    dates, times = set(), []
    for index, tier in INDEXES.items():
        path = CACHE / f"{index}.xls"
        times.append(fetched_at(path))
        sheet = xlrd.open_workbook(str(path)).sheet_by_index(0)
        source[index] = dict(url="https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/"
                                 f"autofile/cons/{index}cons.xls", sha256=compute_sha256(path), count=sheet.nrows-1)
        for i in range(1, sheet.nrows):
            day, ticker, name, _, code = sheet.row_values(i)[:5]
            dates.add(datetime.strptime(day, "%Y%m%d").date().isoformat())
            if (ticker, name) != (index, tier) or code in members or not re.fullmatch("[0-9]{6}", code):
                raise ValueError(f"{index} 第 {i+1} 行成分无效或重复")
            members[code] = tier
    if len(dates) != 1:
        raise ValueError("三份成分表日期不一致")
    return dict(standard=CSI, source=source, as_of=dates.pop(), fetched_at=max(times), tiers=TIERS,
                mappings={code: members.get(code, "其他") for code in sorted(codes)})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="从本地原件更新快照")
    parser.add_argument("--include-pilot", action="store_true",
                        help="连同试点名单一并核验；只读模式下仅预验，不改写快照")
    args = parser.parse_args()
    codes = set(load_config().by_code())
    if args.include_pilot:
        codes |= set(load_config(PILOT_PATH).by_code())
    for name, data in [("capco_industry", industry(codes)), ("csi_index_tier", indexes(codes))]:
        path = DIRECTORY / f"{name}.json"
        saved = load_json(path)
        if not args.write:
            data["fetched_at"] = saved["fetched_at"]
        data["sha256"] = digest(data)
        validate_snapshot(data, data["standard"])
        if args.write:
            save_json(path, data)
        elif args.include_pilot:
            # 只读预验：确认已发布快照与本地原件一致，但不提前写入试点映射。
            overlap = saved["mappings"].keys() & data["mappings"].keys()
            mismatch = sorted(k for k in overlap if saved["mappings"][k] != data["mappings"][k])
            if mismatch:
                raise ValueError(f"{name} 已发布映射与缓存不符：{', '.join(mismatch)}")
            print(data["standard"], data["as_of"], len(data["mappings"]), "家公司预验通过（未写入快照）")
            continue
        elif data != saved:
            raise ValueError(f"{name} 快照与缓存不符")
        print(data["standard"], data["as_of"], len(data["mappings"]), "家公司核验通过")


if __name__ == "__main__":
    main()
