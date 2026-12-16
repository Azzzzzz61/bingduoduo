"""按代码解析分类快照，校验来源、内容摘要及门类和大类的对应关系。"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Any

from jsonschema import validate

from .config import ROOT, load_json

DIRECTORY = ROOT / "config/classifications"
TIERS = ["沪深300", "中证500", "中证1000", "其他"]
INDEXES = dict(zip(("000300", "000905", "000852"), TIERS))
CAPCO = "中国上市公司协会上市公司行业分类"
CSI = "中证宽基指数成分"
UNKNOWN = dict(sector_code="", sector_name="未分类", industry_code="", industry_name="未分类")

HASH = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
NAME = {"type": "string", "pattern": r"^\S+$"}
SECTOR = {"type": "string", "pattern": "^[A-Z]$"}
INDUSTRY = {"type": "string", "pattern": "^[0-9]{2}$"}


def digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def fields(**properties: Any) -> dict[str, Any]:
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


def tree(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sectors: dict[str, dict[str, Any]] = {}
    industries: dict[str, tuple[str, str]] = {}
    for row in sorted(rows, key=lambda r: (r["sector_code"], r["industry_code"])):
        sector, industry = row["sector_code"], row["industry_code"]
        group = sectors.setdefault(sector, dict(code=sector, name=row["sector_name"], industries=[]))
        pair = (sector, row["industry_name"])
        if group["name"] != row["sector_name"] or industries.get(industry, pair) != pair:
            raise ValueError("门类或大类代码对应多个名称或上级")
        if industry not in industries:
            group["industries"].append(dict(code=industry, name=row["industry_name"]))
            industries[industry] = pair
    return list(sectors.values())


def validate_snapshot(data: dict[str, Any], standard: str) -> None:
    props: dict[str, Any] = dict(standard={"const": standard}, as_of=NAME, fetched_at=NAME, sha256=HASH)
    if standard == CAPCO:
        props.update(version=NAME, sectors={"type": "array"},
                     source=fields(url={"type": "string", "pattern": r"^https://sp\.capco\.org\.cn:82/file/\S+\.pdf$"},
                                   sha256=HASH))
        mapping = fields(sector_code=SECTOR, sector_name=NAME, industry_code=INDUSTRY,
                         industry_name=NAME, source_page=dict(type="integer", minimum=1))
    else:
        props.update(tiers={"const": TIERS}, source=fields(**{
            code: fields(url={"const": "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/"
                                       f"autofile/cons/{code}cons.xls"}, sha256=HASH,
                         count={"const": int(tier[2:])})
            for code, tier in INDEXES.items()
        }))
        mapping = {"enum": TIERS}
    props["mappings"] = dict(type="object", propertyNames={"pattern": "^[0-9]{6}$"},
                             additionalProperties=mapping)
    validate(data, fields(**props))
    fetched = datetime.fromisoformat(data["fetched_at"])
    cutoff = date.fromisoformat(data["as_of"])
    if not fetched.tzinfo or cutoff > fetched.date() or fetched > datetime.now(timezone.utc):
        raise ValueError(f"{standard} 抓取时间或基准日无效")
    if standard == CAPCO:
        if data["sectors"] != tree(list(data["mappings"].values())):
            raise ValueError("行业树和公司映射不一致")
        period = {(6, 30): "上半年", (12, 31): "下半年"}.get((cutoff.month, cutoff.day))
        if not period or data["version"] != f"{cutoff.year}年{period}上市公司行业分类结果":
            raise ValueError("中上协版本与基准日不符")
    if data["sha256"] != digest({k: v for k, v in data.items() if k != "sha256"}):
        raise ValueError(f"{standard} 快照 SHA-256 校验失败")


def snapshots() -> tuple[dict[str, Any], dict[str, Any]]:
    capco = load_json(DIRECTORY / "capco_industry.json")
    csi = load_json(DIRECTORY / "csi_index_tier.json")
    validate_snapshot(capco, CAPCO)
    validate_snapshot(csi, CSI)
    return capco, csi


def classify(code: str, capco: dict[str, Any], csi: dict[str, Any]) -> dict[str, str]:
    row = capco["mappings"].get(code, UNKNOWN)
    return {**{k: row[k] for k in UNKNOWN}, "index_tier": csi["mappings"].get(code, "其他")}
