"""扫描公告、暂存核验、发布。预估模式只写忽略的本地缓存。"""

from __future__ import annotations

import fcntl
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .build import run_build
from .collect import SHANGHAI_TZ, cache_report, discover_reports
from .config import (
    CACHE_DIR,
    CONFIG_PATH,
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    MANIFEST_PATH,
    PILOT_PATH,
    ROOT,
    SECTIONS_INDEX_PATH,
    CompanyConfig,
    ProjectConfig,
    load_config,
    load_json,
    load_manifest,
    load_sections_index,
    save_json,
    save_text,
)
from .extract import (
    Engine,
    Row,
    extract_ledger_for_company_year,
    extract_plans_for_company,
)
from .schemas import validate_companies_config
from .sections import run_sections
from .verify import run_verify


def merge_companies(companies: tuple[CompanyConfig, ...], output: Path = CONFIG_PATH) -> None:
    raw = load_json(CONFIG_PATH)
    known = {c["code"]: c for c in raw["companies"]}
    for company in companies:
        row = asdict(company)
        if company.code in known and known[company.code] != row:
            raise ValueError(f"{company.code} 已登记且信息不同，请核实")
        known[company.code] = row
    raw["companies"] = list(known.values())
    validate_companies_config(raw)
    save_json(output, raw)


def _scan(cfg: ProjectConfig, selected: tuple[CompanyConfig, ...], stage: Path) -> list[Row]:
    manifest = load_manifest()
    locked = {r["announcement_id"]: r for r in manifest["reports"]}
    today = datetime.now(SHANGHAI_TZ).date()
    scope = replace(cfg, disclosures_until=str(today), last_year=max(today.year - 1, cfg.last_year))
    for company in selected:
        discovered = discover_reports(company, scope)
        if not discovered:
            raise ValueError(f"{company.name} 巨潮未返回完整年报，请检查查询条件")
        for row in discovered:
            old = locked.setdefault(row["announcement_id"], row)
            if (old["code"], old["year"]) != (row["code"], row["year"]):
                raise ValueError("同一公告 ID 对应不同公司或年份")
        print(f"{company.name} 查到 {len(discovered)} 份年报（含修订）", flush=True)

    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(cache_report, locked.values()))
    for row in rows:
        if "error" in row:
            raise ValueError(f"{row['company']} {row['year']} 下载失败：{row['error']}")
    covered = {(r["code"], r["year"]) for r in rows}
    missing = [(c.code, y) for c in cfg.companies for y in cfg.years if (c.code, y) not in covered]
    if missing:
        raise ValueError(f"缺少年报：{missing}，未调用模型")
    rows.sort(key=lambda r: (r["code"], r["year"], r["disclosure_date"], r["announcement_id"]))
    index = (
        {r["announcement_id"]: r for r in load_sections_index()} if SECTIONS_INDEX_PATH.exists() else {}
    )
    changes = [
        r
        for r in rows
        if index.get(r["announcement_id"], {}).get("sha256") != r["sha256"]
        or "error" in index[r["announcement_id"]]
    ]
    if changes:
        if run_sections(changes, stage / "changes.json"):
            raise ValueError("部分年报无法定位经营计划，请检查上面的切片结果")
        index.update({r["announcement_id"]: r for r in load_json(stage / "changes.json")})
    save_json(stage / "sections.json", [index[r["announcement_id"]] for r in rows])
    # 年报分批披露，先处理已有的新年报，全部公司齐备才推进共同覆盖范围。
    raw = load_json(stage / "companies.json")
    while all((c.code, raw["last_year"] + 1) in covered for c in cfg.companies):
        raw["last_year"] += 1
    if rows != manifest["reports"]:
        raw["disclosures_until"] = manifest["as_of"] = str(today)
    save_json(stage / "companies.json", raw)
    save_json(stage / "reports.json", {**manifest, "reports": rows})
    return rows


def _process(engine: Engine, company: CompanyConfig, rows: list[Row]) -> None:
    reports = [r for r in rows if r["code"] == company.code]
    latest = {r["year"]: r for r in reports if "更新前" not in r["title"]}
    for r in reports:
        latest.setdefault(r["year"], r)
    before = engine.isolated
    plans = extract_plans_for_company(engine, company, list(latest.values()))
    if engine.isolated != before:
        return
    # 人工选择的老版本计划继续绑定对应的老版 PDF。
    by_id = {r["announcement_id"]: r for r in reports}
    for plan in plans:
        latest[plan["report_year"]] = by_id[plan["report_id"]]
    for year, report in latest.items():
        if year - 1 in latest:
            extract_ledger_for_company_year(engine, latest[year - 1], report, plans)


def _publish(stage: Path, engine: Engine) -> int:
    config, manifest, index = (stage / f"{name}.json" for name in ("companies", "reports", "sections"))
    if run_verify(
        config=config, manifest_path=manifest, index=index, plans=engine.plans, ledgers=engine.ledgers
    ):
        return 1
    files = [(config, CONFIG_PATH), (manifest, MANIFEST_PATH), (index, SECTIONS_INDEX_PATH)]
    for source, target in ((engine.plans, CURATED_PLANS_DIR), (engine.ledgers, CURATED_LEDGERS_DIR)):
        files.extend((p, target / p.name) for p in source.glob("*.json"))
    for src, dest in files:
        if not dest.exists() or src.read_bytes() != dest.read_bytes():
            save_text(dest, src.read_text(encoding="utf-8"))
    if run_build():
        return 1
    for script in ("build", "build:offline"):
        subprocess.run(["pnpm", script], cwd=ROOT / "web", check=True)
    return 0


def run_sync(
    *, pilot: bool = False, dry_run: bool = False, limit: int | None = None, force: bool = False
) -> int:
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with (CACHE_DIR / "sync.lock").open("a") as lock, TemporaryDirectory(dir=CACHE_DIR) as tmp:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("已有同步任务在运行") from None
        stage = Path(tmp)
        cfg = load_config()
        candidates = load_config(PILOT_PATH).companies if pilot else cfg.companies
        # 分批执行时优先选尚无计划的公司。
        if limit:
            candidates = tuple(
                sorted(candidates, key=lambda c: (CURATED_PLANS_DIR / f"{c.code}.json").exists())
            )
        selected = candidates[:limit]
        engine = Engine(dry_run=dry_run, force=force, plans=stage / "plans", ledgers=stage / "ledgers")
        merge_companies(selected, stage / "companies.json")
        shutil.copytree(CURATED_PLANS_DIR, engine.plans)
        shutil.copytree(CURATED_LEDGERS_DIR, engine.ledgers)
        try:
            rows = _scan(load_config(stage / "companies.json"), selected, stage)
            for company in selected:
                _process(engine, company, rows)
        finally:
            engine.summary()
        if engine.isolated:
            print("有待复核条目，未发布本批。已通过的批次保留在缓存，下次重新核验后复用。")
            return 1
        return 0 if dry_run else _publish(stage, engine)
