"""校验结构化数据并导出前端消费的分片（web/public/data）。"""

from __future__ import annotations

import json
from collections import Counter
from itertools import groupby
from pathlib import Path
from typing import Any

from .config import (
    CONFIG_PATH,
    MANIFEST_PATH,
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    SECTIONS_INDEX_PATH,
    WEB_DATA_PATH,
    load_config,
    load_json,
    load_manifest,
    load_sections_index,
    save_text,
)
from .classifications import classify, digest, snapshots, tree
from .schemas import MARKETS, LEDGER_STATUSES, RESOLVED_OUTCOME_STATUSES, STATUS_DEFINITIONS
from .evaluation import evaluate, maturity_result
from .verify import run_verify


def _report_ref(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "announcement_id": report["announcement_id"],
        "year": report["year"],
        "title": report["title"],
        "disclosure_date": report["disclosure_date"],
        "url": report["url"],
        "pages": report.get("pages"),
    }


def compute_ledger_stats(items: list[dict[str, Any]], version: str = "1.0",
                         maturities: tuple[str, ...] = ()) -> dict[str, Any]:
    """统计单家公司在单个执行年度的收录计划结构分布。"""
    counts = Counter(item["status"] for item in items)
    status_counts = {status: counts.get(status, 0) for status in LEDGER_STATUSES}
    total = len(items)
    resolved = sum(counts.get(s, 0) for s in RESOLVED_OUTCOME_STATUSES)
    directional = status_counts["方向性"]
    stats = {
        "schema_version": version,
        "total": total,
        "resolved": resolved,
        "reached": status_counts["达标"],
        "partial": status_counts["部分兑现"],
        "missed": status_counts["未达标"],
        "unverified": status_counts["待核实"],
        "directional": directional,
        "not_due": status_counts["未到期"],
        "resolved_ratio": round(resolved / total, 4) if total else 0.0,
        "directional_ratio": round(directional / total, 4) if total else 0.0,
        "status_counts": status_counts,
    }
    if version == "1.0":
        return stats
    numeric = [x for x in items if x["target_type"] == "数值"]
    due = [x for x in numeric if x["counts_in_summary"] and x["evaluation"]
           and x["evaluation"]["is_expired"]]
    outcomes = list(maturities)
    for item in due:
        if item["evaluation"]["kind"] == "group":
            outcomes.extend(p["status"] for p in evaluate(item)["parts"])
        else:
            outcomes.append(item["status"])
    q = len(outcomes)
    d = sum(status in ("达标", "未达标") for status in outcomes)
    h = outcomes.count("达标")
    return dict(stats, Q=q, D=d, H=h, total_plan_count=total, numeric_plan_count=len(numeric),
                numeric_plan_rate=len(numeric) / total if total else None,
                hit_rate=h / d if d else None, coverage_rate=d / q if q else None,
                ranking_eligible=d >= 2)


def annual_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """入榜门槛不影响公司等权统计。"""
    rates = [r["hit_rate"] for r in rows if r["D"]]
    totals = {k: sum(r[k] for r in rows) for k in ("H", "D", "Q", "numeric_plan_count", "total_plan_count")}
    return dict(totals, company_count=len(rows), covered_companies=len(rates),
                equal_weight_rate=sum(rates) / len(rates) if rates else None,
                hit_rate=totals["H"] / totals["D"] if totals["D"] else None,
                coverage_rate=totals["D"] / totals["Q"] if totals["Q"] else None,
                numeric_plan_rate=totals["numeric_plan_count"] / totals["total_plan_count"] if totals["total_plan_count"] else None,
                status_counts={k: sum(r["status_counts"][k] for r in rows) for k in LEDGER_STATUSES})


def assemble_site_data(*, config: Path = CONFIG_PATH, manifest_path: Path = MANIFEST_PATH,
                       index: Path = SECTIONS_INDEX_PATH, plans: Path = CURATED_PLANS_DIR,
                       ledgers: Path = CURATED_LEDGERS_DIR) -> dict[str, Any]:
    """读取全部已规范化数据并组装为前端强类型消费包。"""
    cfg = load_config(config)
    capco, csi = snapshots()
    manifest = load_manifest(manifest_path)
    reports = manifest["reports"]
    reports_by_id = {r["announcement_id"]: r for r in reports}

    # 按公告 ID 映射项目明细表页码区间
    project_tables_by_id: dict[str, list[dict[str, Any]]] = {}
    if index.exists():
        for entry in load_sections_index(index):
            tables = [
                {
                    "title": sec["title"],
                    "first_page": sec["first"],
                    "last_page": sec["last"],
                }
                for sec in entry.get("sections", [])
                if sec["kind"] == "project_table"
            ]
            project_tables_by_id[entry["announcement_id"]] = tables

    # 加载全部年度对账账本（按执行年份倒序）
    ledgers_by_code: dict[str, list[dict[str, Any]]] = {c.code: [] for c in cfg.companies}
    execution_years: list[int] = []

    ledger_data = [load_json(p) for p in sorted(ledgers.glob("*.json"), reverse=True)]
    # 到期年按独立项考核，计划结构仍归原收录年，不复制原计划条目。
    carry: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for ledger in ledger_data:
        for company in ledger["companies"]:
            for x in company["items"]:
                if "maturity" in x:
                    carry.setdefault((company["code"], x["due_year"]), []).append(dict(
                        **maturity_result(x), metric=x["metric"], target=x["target"], id=x["id"],
                        origin_year=ledger["execution_year"], plan_page=x["plan_page"],
                        plan_quote=x["plan_quote"],
                        plan_report=_report_ref(reports_by_id[company["plan_report_id"]]),
                    ))
    for ledger in ledger_data:
        exec_year = ledger["execution_year"]
        execution_years.append(exec_year)
        version = ledger["schema_version"]
        for comp in ledger["companies"]:
            code = comp["code"]
            if code not in ledgers_by_code:
                continue
            items = comp["items"]
            maturities = carry.get((code, exec_year), [])
            stats = compute_ledger_stats(items, version, tuple(m["status"] for m in maturities))
            for item in items:
                if item.get("evaluation"):
                    item["progress"] = evaluate(item)
            ledgers_by_code[code].append(
                {
                    "execution_year": exec_year,
                    "plan_report_year": ledger["plan_report_year"],
                    "result_report_year": ledger["result_report_year"],
                    "plan_report": _report_ref(reports_by_id[comp["plan_report_id"]]),
                    "result_report": _report_ref(reports_by_id[comp["result_report_id"]]),
                    "score": comp["score"],
                    "stats": stats,
                    "schema_version": version,
                    "target_shift": comp["target_shift"],
                    "items": items,
                    "maturities": maturities,
                }
            )

    # 加载每家公司历年经营计划并组装最终公司列表
    companies_payload: list[dict[str, Any]] = []

    for company in cfg.companies:
        comp_reports = sorted(
            (r for r in reports if r["code"] == company.code),
            key=lambda r: (r["year"], r["disclosure_date"]),
            reverse=True,
        )
        reports_payload = [
            {
                **_report_ref(r),
                **({"text_issue": r["text_issue"]} if r.get("text_issue") else {}),
                "project_tables": project_tables_by_id.get(r["announcement_id"], []),
            }
            for r in comp_reports
        ]

        plan_file = plans / f"{company.code}.json"
        plans_by_year: list[dict[str, Any]] = []
        if plan_file.exists():
            plan_data = load_json(plan_file)
            sorted_plans = sorted(
                plan_data["plans"],
                key=lambda p: (p["report_year"], p["report_id"]),
                reverse=True,
            )
            for (report_year, report_id), group in groupby(
                sorted_plans,
                key=lambda p: (p["report_year"], p["report_id"]),
            ):
                group_items = [
                    {
                        "topic": p["topic"],
                        "plan_summary": p["plan_summary"],
                        "source_page": p["source_page"],
                        "source_quote": p["source_quote"],
                    }
                    for p in group
                ]
                plans_by_year.append(
                    {
                        "report_year": report_year,
                        "planning_year": report_year + 1,
                        "report": _report_ref(reports_by_id[report_id]),
                        "project_tables": project_tables_by_id.get(report_id, []),
                        "items": group_items,
                    }
                )

        companies_payload.append(
            {
                "code": company.code,
                "name": company.name,
                **classify(company.code, capco, csi),
                "exchange": company.exchange,
                "market": company.market,
                "reports": reports_payload,
                "ledgers": ledgers_by_code[company.code],
                "plans_by_year": plans_by_year,
            }
        )

    metadata = {
        "schema_version": "2.0",
        "as_of": manifest["as_of"],
        "report_year_range": [cfg.first_year, cfg.last_year],
        "execution_years": execution_years,
        "tiers": csi["tiers"],
        "classifications": {
            key: {k: snapshot[k] for k in ("standard", "as_of", "source", "sha256")}
            for key, snapshot in (("capco", capco), ("csi", csi))
        },
        "status_definitions": [
            {k: status[k] for k in ("key", "label", "group", "short_desc", "description")}
            for status in STATUS_DEFINITIONS
        ],
    }
    return summarize(metadata, companies_payload)


def summarize(metadata: dict[str, Any], companies: list[dict[str, Any]]) -> dict[str, Any]:
    """全站与精选包共用统计口径，摘要只从当前范围的明细计算。"""
    markets = []
    for market in MARKETS:
        members = [c for c in companies if c["market"] == market]
        if members or market in ("港股", "美股", "日股"):
            markets.append(dict(id=market, label=market, status="active" if members else "planned",
                                company_count=len(members), industries=sorted({c["industry_name"] for c in members})))

    annual, previews = {}, {}
    counts: Counter[str] = Counter()
    for year in metadata["execution_years"]:
        entries = [(c, entry) for c in companies for entry in c["ledgers"] if entry["execution_year"] == year]
        rows = [entry["stats"] for _, entry in entries]
        for row in rows:
            counts.update(row["status_counts"])
        eligible = sorted(((c["code"], e["stats"]) for c, e in entries if e["stats"]["ranking_eligible"]),
                          key=lambda pair: (-pair[1]["hit_rate"], -pair[1]["D"], pair[0]))
        annual[str(year)] = dict(annual_summary(rows), total=sum(r["total"] for r in rows),
                                 recorded_count=len(rows), company_count=len(companies), eligible_count=len(eligible))
        ranking = []
        for i, (code, stats) in enumerate(eligible[:5]):
            tied = i and stats["hit_rate"] == eligible[i-1][1]["hit_rate"]
            ranking.append(dict(code=code, position=ranking[-1]["position"] if tied else i+1))
        groups: dict[str, list[dict[str, Any]]] = {}
        for c, entry in sorted(entries, key=lambda pair: pair[0]["code"]):
            if entry["target_shift"]:
                groups.setdefault(c["industry_code"], []).append(dict(code=c["code"], **brief(entry)))
        shifts = [group[i] for i in range(3) for group in groups.values() if i < len(group)]
        previews[str(year)] = dict(ranking=ranking, shifts=shifts[:3])

    summary = dict(company_count=len(companies), report_count=sum(len(c["reports"]) for c in companies),
                   plan_count=sum(len(p["items"]) for c in companies for p in c["plans_by_year"]),
                   ledger_item_count=sum(counts.values()), status_counts={k: counts[k] for k in LEDGER_STATUSES})
    return dict(metadata, markets=markets, sectors=tree(companies), summary=summary, annual_summary=annual,
                previews=previews, companies=companies)


def brief(entry: dict[str, Any]) -> dict[str, str]:
    return {key: entry["target_shift"][key] for key in ("topic", "summary")}


def shards(payload: dict[str, Any]) -> dict[str, Any]:
    """在线文件路径也是内联包的键。目录保留轮换自选所需的短摘要。"""
    manifest = {k: v for k, v in payload.items() if k not in ("companies", "version")}
    directory = []
    files: dict[str, Any] = {"directory.json": directory}
    for year in manifest["execution_years"]:
        files[f"search/{year}.json"] = []
    for c in payload["companies"]:
        files[f"companies/{c['code']}.json"] = c
        identity = {k: v for k, v in c.items() if k not in ("ledgers", "reports", "plans_by_year")}
        stats, shifts = {}, {}
        for entry in c["ledgers"]:
            year = str(entry["execution_year"])
            stats[year] = {k: entry["stats"][k] for k in (
                "total", "status_counts", "Q", "D", "H", "numeric_plan_count", "hit_rate",
                "numeric_plan_rate", "ranking_eligible")}
            if entry["target_shift"]:
                shifts[year] = brief(entry)
            for item in entry["items"]:
                files[f"search/{year}.json"].append(dict(
                    code=c["code"], **{k: item[k] for k in ("id", "metric", "target", "actual", "status")}))
        directory.append(dict(identity, stats=stats, shifts=shifts))
    files["manifest.json"] = manifest
    manifest["version"] = digest(files)
    return files


def write_shards(output: Path, files: dict[str, Any]) -> None:
    for name, value in files.items():
        save_text(output / name, json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")
    for pattern in ("companies/??????.json", "search/????.json"):
        for path in output.glob(pattern):
            if path.relative_to(output).as_posix() not in files and path.stem.isdigit():
                path.unlink()


def run_build(output: Path = WEB_DATA_PATH, skip_pdf_check: bool = False) -> int:
    verify_code = run_verify(skip_pdf_check=skip_pdf_check)
    if verify_code:
        return verify_code
    files = shards(assemble_site_data())
    write_shards(output, files)
    print(f"已生成 {len(files)} 份前端分片：{output}")
    return 0
