"""项目路径、配置加载与通用文件工具。"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from .schemas import validate_companies_config

# 项目根目录：/Users/a1/Projects/饼
ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config/companies.json"
CACHE_DIR = ROOT / "data/cache"
PDF_CACHE_DIR = CACHE_DIR / "pdf"
SECTIONS_CACHE_DIR = CACHE_DIR / "sections"
CATALOG_CACHE_DIR = CACHE_DIR / "catalog"
MANIFEST_PATH = ROOT / "data/manifest/reports.json"
SECTIONS_INDEX_PATH = ROOT / "data/processed/sections.json"
CURATED_PLANS_DIR = ROOT / "data/curated/plans"
CURATED_LEDGERS_DIR = ROOT / "data/curated/ledgers"
WEB_DATA_PATH = ROOT / "web/public/data"


@dataclass(frozen=True)
class CompanyConfig:
    """单个追踪公司的配置元信息。"""

    code: str
    name: str
    org_id: str
    exchange: str
    market: str
    listed_date: str | None = None

    def pre_listing(self, year: int) -> bool:
        return bool(self.listed_date and year < int(self.listed_date[:4]))


@dataclass(frozen=True)
class ProjectConfig:
    """项目整体采集范围与公司名录配置。"""

    first_year: int
    last_year: int
    disclosures_until: str
    companies: tuple[CompanyConfig, ...]

    @property
    def years(self) -> range:
        return range(self.first_year, self.last_year + 1)

    def by_code(self) -> dict[str, CompanyConfig]:
        return {company.code: company for company in self.companies}


def load_json(path: Path) -> Any:
    """以 UTF-8 读取 JSON 文件。"""
    return json.loads(path.read_text(encoding="utf-8"))


def save_text(path: Path, content: str) -> None:
    """原子写入文本文件并设为 0644 权限，避免中途写坏目标文件或产生 0600 不可读分片。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as tmp:
            tmp.write(content)
            tmp_path = tmp.name
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def save_json(path: Path, data: Any) -> None:
    """原子写入格式化 JSON 文件（保留中文字符）。"""
    save_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def json_digest(value: Any, *, compact: bool = False) -> str:
    """抽取断点保留默认空格，分类快照使用紧凑分隔符。两者均按键排序。"""
    separators = (",", ":") if compact else None
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=separators)
    return hashlib.sha256(raw.encode()).hexdigest()


def compute_sha256(path: Path) -> str:
    """分块计算文件 SHA-256 哈希。"""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def normalize_text(text: str) -> str:
    """去除所有空白符（空格、换行、制表符），用于稳健比对 PDF 跨行原句。"""
    return re.sub(r"\s+", "", text)


def pdf_path_for(announcement_id: str) -> Path:
    """根据巨潮公告 ID 返回本地 PDF 缓存路径。"""
    return PDF_CACHE_DIR / f"{announcement_id}.pdf"


def load_config(path: Path = CONFIG_PATH) -> ProjectConfig:
    """加载 config/companies.json 为强类型配置对象。"""
    raw = load_json(path)
    validate_companies_config(raw)
    companies = tuple(
        CompanyConfig(
            code=item["code"],
            name=item["name"],
            org_id=item["org_id"],
            exchange=item["exchange"],
            market=item["market"],
            listed_date=item.get("listed_date"),
        )
        for item in raw["companies"]
    )
    return ProjectConfig(
        first_year=int(raw["first_year"]),
        last_year=int(raw["last_year"]),
        disclosures_until=str(raw["disclosures_until"]),
        companies=companies,
    )


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    """读取年报原件清单（data/manifest/reports.json）。"""
    return load_json(path)


def load_sections_index(path: Path = SECTIONS_INDEX_PATH) -> list[dict[str, Any]]:
    """读取年报章节切分索引（data/processed/sections.json）。"""
    return load_json(path)


PILOT_PATH = ROOT / "config/pilot_companies.json"


def deepseek_settings(path: Path = ROOT / ".env", *, require_key: bool = True) -> dict[str, str]:
    """仅解析需要的键值，不执行 shell，也不修改进程环境。"""
    values = {}
    keys = ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL")
    if not all(k in os.environ for k in keys) and path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.strip().removeprefix("export ").partition("=")
            if sep and name.strip().startswith("DEEPSEEK_"):
                values[name.strip()] = value.strip().strip("\"'")
    settings = {
        key: os.environ.get(key, values.get(key, default)).strip()
        for key, default in (
            ("DEEPSEEK_API_KEY", ""),
            ("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            ("DEEPSEEK_MODEL", "deepseek-chat"),
        )
    }
    if require_key and not settings["DEEPSEEK_API_KEY"]:
        raise ValueError("缺少 DEEPSEEK_API_KEY，请在项目根目录 .env 中填写密钥，或使用 --dry-run 免费估算。")
    return settings
