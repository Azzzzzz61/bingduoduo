"""校验结构化数据并导出前端消费的统一数据包（web/src/data/site-data.json）。"""

from __future__ import annotations

from collections import Counter
from itertools import groupby
from pathlib import Path
from typing import Any

from .config import (
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    SECTIONS_INDEX_PATH,
    WEB_DATA_PATH,
    load_config,
    load_json,
    load_manifest,
    load_sections_index,
    save_json,
)
from .schemas import CAP_TIERS, MARKETS, LEDGER_STATUSES, RESOLVED_OUTCOME_STATUSES, STATUS_DEFINITIONS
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


def compute_ledger_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    """统计单家公司在单个执行年度的承诺结构分布。"""
    counts = Counter(item["status"] for item in items)
    status_counts = {status: counts.get(status, 0) for status in LEDGER_STATUSES}
    total = len(items)
    resolved = sum(counts.get(s, 0) for s in RESOLVED_OUTCOME_STATUSES)
    directional = status_counts["方向性"]
    weighted = status_counts["达标"] + 0.5 * status_counts["部分兑现"]
    return {
        "total": total,
        "resolved": resolved,
        "reached": status_counts["达标"],
        "partial": status_counts["部分兑现"],
        "missed": status_counts["未达标"],
        "unverified": status_counts["待核实"],
        "directional": directional,
        "not_due": status_counts["未到期"],
        "delivery_rate": round(weighted / resolved, 4) if resolved else None,
        "quantified_rate": round((total - directional) / total, 4) if total else 0.0,
        "resolved_ratio": round(resolved / total, 4) if total else 0.0,
        "directional_ratio": round(directional / total, 4) if total else 0.0,
        "status_counts": status_counts,
    }


def assemble_site_data() -> dict[str, Any]:
    """读取全部已规范化数据并组装为前端强类型消费包。"""
    cfg = load_config()
    manifest = load_manifest()
    reports = manifest["reports"]
    reports_by_id = {r["announcement_id"]: r for r in reports}

    # 按公告 ID 映射项目明细表页码区间
    project_tables_by_id: dict[str, list[dict[str, Any]]] = {}
    if SECTIONS_INDEX_PATH.exists():
        for entry in load_sections_index():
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
    ledger_status_counter: Counter[str] = Counter()
    total_ledger_items = 0

    for ledger_path in sorted(CURATED_LEDGERS_DIR.glob("*.json"), reverse=True):
        ledger = load_json(ledger_path)
        exec_year = ledger["execution_year"]
        execution_years.append(exec_year)
        for comp in ledger["companies"]:
            code = comp["code"]
            if code not in ledgers_by_code:
                continue
            items = comp["items"]
            total_ledger_items += len(items)
            ledger_status_counter.update(item["status"] for item in items)
            ledgers_by_code[code].append(
                {
                    "execution_year": exec_year,
                    "plan_report_year": ledger["plan_report_year"],
                    "result_report_year": ledger["result_report_year"],
                    "plan_report": _report_ref(reports_by_id[comp["plan_report_id"]]),
                    "result_report": _report_ref(reports_by_id[comp["result_report_id"]]),
                    "score": comp["score"],
                    "stats": compute_ledger_stats(items),
                    "target_shift": comp["target_shift"],
                    "items": items,
                }
            )

    # 加载每家公司历年经营计划并组装最终公司列表
    industries = list(dict.fromkeys(c.industry for c in cfg.companies))
    companies_payload: list[dict[str, Any]] = []
    total_plan_items = 0

    for company in cfg.companies:
        comp_reports = sorted(
            (r for r in reports if r["code"] == company.code),
            key=lambda r: (r["year"], r["disclosure_date"]),
            reverse=True,
        )
        reports_payload = [
            {
                **_report_ref(r),
                "project_tables": project_tables_by_id.get(r["announcement_id"], []),
            }
            for r in comp_reports
        ]

        plan_file = CURATED_PLANS_DIR / f"{company.code}.json"
        plans_by_year: list[dict[str, Any]] = []
        if plan_file.exists():
            plan_data = load_json(plan_file)
            sorted_plans = sorted(
                plan_data["plans"],
                key=lambda p: (p["report_year"], p["report_id"]),
                reverse=True,
            )
            total_plan_items += len(sorted_plans)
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
                "industry": company.industry,
                "exchange": company.exchange,
                "market": company.market,
                "cap_tier": company.cap_tier,
                "reports": reports_payload,
                "ledgers": ledgers_by_code[company.code],
                "plans_by_year": plans_by_year,
            }
        )

    markets: list[dict[str, Any]] = []
    for market in MARKETS:
        members = [c for c in cfg.companies if c.market == market]
        if members or market in ("港股", "美股", "日股"):
            markets.append({
                "id": market,
                "label": market,
                "status": "active" if members else "planned",
                "company_count": len(members),
                "industries": sorted({c.industry for c in members}),
            })

    return {
        "markets": markets,
        "cap_tiers": list(CAP_TIERS),
        "schema_version": "1.0",
        "as_of": manifest["as_of"],
        "report_year_range": [cfg.first_year, cfg.last_year],
        "industries": industries,
        "execution_years": sorted(execution_years, reverse=True),
        "status_definitions": STATUS_DEFINITIONS,
        "summary": {
            "company_count": len(companies_payload),
            "report_count": len(reports),
            "plan_count": total_plan_items,
            "ledger_item_count": total_ledger_items,
            "status_counts": {
                status: ledger_status_counter.get(status, 0) for status in LEDGER_STATUSES
            },
        },
        "companies": companies_payload,
    }


def run_build(output: Path = WEB_DATA_PATH, skip_pdf_check: bool = False) -> int:
    """先执行全量校验，再写出前端消费数据包。"""
    verify_code = run_verify(skip_pdf_check=skip_pdf_check)
    if verify_code != 0:
        return verify_code

    payload = assemble_site_data()
    save_json(output, payload)
    print(f"\n[OK] 已生成前端数据包：{output}")
    return 0
