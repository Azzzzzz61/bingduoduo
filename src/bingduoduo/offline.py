"""按指定范围读取已校验分片，复用在线版的预聚合与索引生成。"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from .build import shards, summarize
from .config import WEB_DATA_PATH, load_json


def bundle(root: Path, *, sector: str = "", industry: str = "", tier: str = "",
           codes: str = "", include_search: bool = True) -> dict[str, Any]:
    manifest = load_json(root / "manifest.json")
    directory = load_json(root / "directory.json")
    wanted = {v.strip() for v in codes.split(",")} if codes else set()
    if wanted - {c["code"] for c in directory} or any(not re.fullmatch("[0-9]{6}", c) for c in wanted):
        raise ValueError("精选包包含未收录或格式错误的代码")
    selected = [c for c in directory if (not wanted or c["code"] in wanted)
                and (not sector or sector in (c["sector_name"], c["sector_code"]))
                and (not industry or industry in (c["industry_name"], c["industry_code"]))
                and (not tier or tier == c["index_tier"])]
    if not selected:
        raise ValueError("没有公司符合精选条件")
    if sector or industry or tier or codes:
        manifest["scope"] = " · ".join(v for v in (sector, industry, tier, codes) if v)
    companies = [load_json(root / "companies" / f"{c['code']}.json") for c in selected]
    files = shards(summarize(manifest, companies))
    if files["directory.json"] != selected or (
        "scope" not in manifest and files["manifest.json"]["version"] != manifest["version"]
    ):
        raise ValueError("分片版本不一致，请重新执行 make build-data")
    if not include_search:
        for key in [k for k in files if k.startswith("search/")]:
            del files[key]
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("sector", "industry", "tier", "codes"):
        parser.add_argument("--" + field, default="")
    parser.add_argument(
        "--omit-search",
        action="store_true",
        help="跳过纯派生的 search/*.json，由离线端从 companies/*.json 即时重建",
    )
    parsed = parser.parse_args()
    filters = {field: getattr(parsed, field) for field in ("sector", "industry", "tier", "codes")}
    try:
        files = bundle(WEB_DATA_PATH, include_search=not parsed.omit_search, **filters)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(files, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
