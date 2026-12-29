"""校验结构化数据并导出前端消费的分片（web/public/data）。"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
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
    normalize_text,
    save_text,
)
from .classifications import classify, digest, snapshots, tree
from .schemas import MARKETS, LEDGER_STATUSES, RESOLVED_OUTCOME_STATUSES, STATUS_DEFINITIONS
from .evaluation import evaluate, maturity_result
from .verify import run_verify

_PLACEHOLDER_SHIFT_TOPIC = "方向性计划"
_SUBSTANTIVE_SHIFT_RE = re.compile(
    r"下调|上调|降至|再降|微降|调降|提高至|增至|上移|下移|缩减|收缩|降幅|增幅|由\s*[\d,.]+.*?(?:至|为|降|增)"
)
_EXPLICIT_CHANGE_RE = re.compile(
    r"取消|新增|转为|改为|不再|调整为|转向|下调|上调|缩减|收缩|扩大|压缩|合并披露|分场"
)
_DOWNGRADE_SHIFT_RE = re.compile(
    r"下调|降至|再降|微降|调降|下移|缩减|收缩|减少"
    r"|取消.*?(?:目标|定量|指标)"
    r"|不再(?:提|列|设定|给出).*?(?:目标|定量|指标)"
    r"|由\s*[\d,.]+.*?降(?:至|低|为)"
)

_TOPIC_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("营收/销售额", re.compile(
        r"营业收入|营业总收入|总营收|营收|销售额|销售收入|销售金额|签约金额|合同销售|新签合同"
        r"|保费收入|利息净收入|总收入|主营业务收入|业务收入|合同额|营业额"
    )),
    ("利润/盈利", re.compile(
        r"净利润|利润总额|毛利|盈利|ROE|净资产收益率|每股收益|归母|息税前|EBITDA|扣非|利润"
    )),
    ("产销/交付量", re.compile(
        r"产量|销量|产销量|销售量|交付量|出货量|发电量|售电量|吞吐量|客运量|货运量|发送量|周转量"
        r"|开采量|加工量|加工总量|炼油|整车|乘用车|商用车|签约面积|销售面积|出栏量|总产|完工量"
        r"|起降|贸易量|金属|磷肥|原油|天然气|煤炭|铜|钴|钼|钨|铌|锂|铝|钢铁|水泥|熟料|生猪|化肥"
        r"|商品煤|自产|采矿|矿产|运输量|售气量|供水量"
    )),
    ("降本/增效/费用", re.compile(
        r"降本|增效|成本|费用|资产负债率|负债|降债|回款|现金流|周转率|费用率|控费|融资利率"
        r"|资本充足率|不良贷款|拨备|精益管理|提质增效|降费|压降"
    )),
    ("ESG/双碳/安全", re.compile(
        r"双碳|碳达峰|碳中和|碳排放|减碳|低碳|绿色|环保|ESG|安全生产|安全管理|零事故|能耗|节能"
        r"|减排|可持续发展|治理|合规|风控|内控|生态"
    )),
    ("出海/国际化", re.compile(
        r"出海|海外|国际|全球化|境外|出口|一带一路|外贸|跨境|欧洲|东南亚|北美|海外市场"
    )),
    ("渠道/门店/客户", re.compile(
        r"门店|开店|新开酒店|开业.*?酒店|签约.*?酒店|渠道|客户|用户|会员|经销商|网点|加盟|直营"
        r"|终端|品牌|营销|电商|线上|市场份额|市占率|市场拓展|拓客"
    )),
    ("研发/创新/新品", re.compile(
        r"研发|创新|新品|新产品|技术|专利|数字化|智能化|AI|人工智能|大模型|算力|芯片|算法|平台"
        r"|软件|科研|攻关|临床|新药|管线|数智"
    )),
    ("产能/项目建设", re.compile(
        r"产能|项目|建设|开工|复工|竣工|投产|扩产|基地|工厂|产线|装置|装机|并网|工程|技改|改造"
        r"|基建|园区|车间|矿山|井|机组|固定资产投资|直接投资|资本性支出|资本开支|资本支出"
        r"|投资支出|投资总额|投资计划|投资完成|核准|资源获取"
    )),
)
_TOPIC_ORDER: tuple[str, ...] = tuple(name for name, _ in _TOPIC_RULES) + ("其他",)

_UNVERIFIED_REASON_ORDER: tuple[str, ...] = (
    "年报未单独披露",
    "口径差异无法同口径核对",
    "仅披露定性进展缺验收结论",
    "其他",
)
_UNVERIFIED_REASON_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("口径差异无法同口径核对", re.compile(
        r"口径|同口径|合并|分部|单位|未说明(?:方向|基准|口径|具体|排名|以)|未明确(?:方向|基准|口径|是|上下|标准|目标)"
        r"|未定义|未界定|未设(?:定)?.*?(?:阈值|数值|标准|目标)|基准|不含|包含|无法折算"
        r"|无法直接(?:比对|换算|推算|核对)|不能(?:代替|等同|直接推算|代表)|未明示|未约定|双向|上下沿"
        r"|难以同口径|不可比|区间外|含贸易|不含贸易|仅披露(?:合并|母公司|整体|集团|总)|按项目披露"
        r"|剩余期限|折算|换算|缺少.*?(?:合计|总额|总计|自用)"
    )),
    ("年报未单独披露", re.compile(
        r"未(?:单独|单列|明确|具体|逐一)?(?:披露|列示|提及|公布|列名|给出|见|提供|查见|说明具体)"
        r"|无(?:相关)?(?:数据|披露|说明|记录|信息)|切片(?:中)?未|年报(?:中)?未|报告(?:中)?未|未披露"
    )),
    ("仅披露定性进展缺验收结论", re.compile(
        r"定性|推进|进展|持续|开展|尚(?:无法|不能|未|在|待核实)|未能(?:据此)?确认|缺(?:乏)?(?:明确)?验收"
        r"|验收标准|未(?:明确)?说明是否(?:完成|达标|达成|投产|实现|完工|建成)|阶段性|进行中|试运营"
        r"|审议通过|不足以(?:核对|确认)|无法(?:确认|判断|核实|据此)|待核"
    )),
)
_ARCHETYPE_ORDER: tuple[str, ...] = ("steady_doer", "low_delivery", "directional_only", "mixed")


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


def is_real_shift(shift: dict[str, Any] | None) -> bool:
    """过滤占位「方向性计划」与前后引文完全一致的无差异变动。"""
    if not shift:
        return False
    if shift.get("topic") == _PLACEHOLDER_SHIFT_TOPIC:
        return False
    before = normalize_text(str(shift.get("before_quote", "")))
    nxt = normalize_text(str(shift.get("next_quote", "")))
    if before and before == nxt:
        return False
    return True


def is_downgrade_shift(shift: dict[str, Any] | None) -> bool:
    """判断实质目标变化摘要是否明确提及下调、收缩或取消定量目标。"""
    if not is_real_shift(shift):
        return False
    return bool(_DOWNGRADE_SHIFT_RE.search(str(shift.get("summary", ""))))


def _shift_sort_key(company: dict[str, Any], entry: dict[str, Any]) -> tuple[int, int, int, str]:
    """为首页目标变化精选提供确定性优先级：实质数值调整 > 明确跨年变更 > 其他实质变动。"""
    summary = str(entry["target_shift"].get("summary", ""))
    has_digit = bool(re.search(r"\d", summary))
    if has_digit and _SUBSTANTIVE_SHIFT_RE.search(summary):
        tier = 2
    elif _EXPLICIT_CHANGE_RE.search(summary):
        tier = 1
    else:
        tier = 0
    return (-tier, -entry["stats"]["D"], -(1 if len(summary) >= 35 else 0), company["code"])


def classify_topic(item: dict[str, Any]) -> str:
    """按规范互斥关键词规则动态归类计划主题（先匹配指标名，再匹配目标表述）。"""
    metric = str(item.get("metric", "") or "")
    target = str(item.get("target", "") or "")
    for name, pattern in _TOPIC_RULES:
        if pattern.search(metric):
            return name
    for name, pattern in _TOPIC_RULES:
        if pattern.search(target):
            return name
    return "其他"


def classify_unverified_reason(item: dict[str, Any]) -> str:
    """按规范互斥规则将「待核实」条目拆分为 4 类成因。"""
    text = f"{item.get('actual', '') or ''} {item.get('result_summary', '') or ''}"
    for reason, pattern in _UNVERIFIED_REASON_RULES:
        if pattern.search(text):
            return reason
    return "其他"


def compute_company_lifetime(company: dict[str, Any]) -> dict[str, Any]:
    """按公司全部已收录对账年度动态计算累计口径与一贯性画像。"""
    ledgers = company.get("ledgers", [])
    years_covered = len(ledgers)
    years_with_d = sum(1 for e in ledgers if e["stats"]["D"] > 0)
    total_items = sum(e["stats"]["total"] for e in ledgers)
    status_counts = {
        status: sum(e["stats"]["status_counts"][status] for e in ledgers)
        for status in LEDGER_STATUSES
    }
    q = sum(e["stats"]["Q"] for e in ledgers)
    d = sum(e["stats"]["D"] for e in ledgers)
    h = sum(e["stats"]["H"] for e in ledgers)
    hit_rate = h / d if d else None
    numeric_plan_count = sum(e["stats"]["numeric_plan_count"] for e in ledgers)
    numeric_plan_rate = numeric_plan_count / total_items if total_items else None
    directional_count = status_counts["方向性"]
    directional_rate = directional_count / total_items if total_items else None
    unverified_rate = status_counts["待核实"] / total_items if total_items else None
    ranking_eligible = d >= 2

    if years_with_d >= 3 and d >= 4 and hit_rate is not None and hit_rate >= 0.70:
        archetype = "steady_doer"
    elif d >= 4 and hit_rate is not None and hit_rate <= 0.35:
        archetype = "low_delivery"
    elif total_items > 0 and directional_count == total_items:
        archetype = "directional_only"
    else:
        archetype = "mixed"

    real_shift_years = sorted(
        e["execution_year"] for e in ledgers if is_real_shift(e.get("target_shift"))
    )
    downgrade_years = sum(1 for e in ledgers if is_downgrade_shift(e.get("target_shift")))
    return {
        "years_covered": years_covered,
        "years_with_D": years_with_d,
        "total_items": total_items,
        "status_counts": status_counts,
        "Q": q,
        "D": d,
        "H": h,
        "hit_rate": hit_rate,
        "numeric_plan_count": numeric_plan_count,
        "numeric_plan_rate": numeric_plan_rate,
        "directional_rate": directional_rate,
        "unverified_rate": unverified_rate,
        "ranking_eligible": ranking_eligible,
        "archetype": archetype,
        "downgrade_years": downgrade_years,
        "real_shift_years": real_shift_years,
    }


def _aggregate_group(
    group: list[dict[str, Any]],
    lifetimes: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """汇总任意公司分组（门类、大类、指数层）的累计硬目标与结构指标。"""
    lts = [lifetimes[c["code"]] for c in group]
    total_items = sum(lt["total_items"] for lt in lts)
    q = sum(lt["Q"] for lt in lts)
    d = sum(lt["D"] for lt in lts)
    h = sum(lt["H"] for lt in lts)
    num_count = sum(lt["numeric_plan_count"] for lt in lts)
    status_counts = {
        status: sum(lt["status_counts"][status] for lt in lts)
        for status in LEDGER_STATUSES
    }
    return {
        "company_count": len(group),
        "companies_with_D": sum(1 for lt in lts if lt["D"] > 0),
        "total_items": total_items,
        "Q": q,
        "D": d,
        "H": h,
        "hit_rate": h / d if d else None,
        "numeric_rate": num_count / total_items if total_items else None,
        "directional_rate": status_counts["方向性"] / total_items if total_items else None,
        "unverified_rate": status_counts["待核实"] / total_items if total_items else None,
        "status_counts": status_counts,
    }


def _compute_insights(
    metadata: dict[str, Any],
    companies: list[dict[str, Any]],
    lifetimes: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """动态预计算全站多维洞察聚合（门类、大类、指数层、主题、待核实成因、四年累计画像）。"""
    # 1. 门类聚合（按 sector_code 升序）
    by_sector: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_industry: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    by_tier: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for comp in companies:
        by_sector[(comp["sector_code"], comp["sector_name"])].append(comp)
        by_industry[(
            comp["sector_code"],
            comp["sector_name"],
            comp["industry_code"],
            comp["industry_name"],
        )].append(comp)
        by_tier[comp["index_tier"]].append(comp)

    sectors = [
        {
            "sector_code": s_code,
            "sector_name": s_name,
            **_aggregate_group(group, lifetimes),
        }
        for (s_code, s_name), group in sorted(by_sector.items(), key=lambda kv: kv[0])
    ]

    # 2. 行业大类聚合（按 sector_code, industry_code 升序）
    industries = []
    for (s_code, s_name, i_code, i_name), group in sorted(by_industry.items(), key=lambda kv: (kv[0][0], kv[0][2])):
        agg = _aggregate_group(group, lifetimes)
        d = agg["D"]
        sample_tier = "primary" if d >= 5 else ("small" if d > 0 else "no_resolved")
        industries.append(
            {
                "sector_code": s_code,
                "sector_name": s_name,
                "industry_code": i_code,
                "industry_name": i_name,
                **agg,
                "sample_tier": sample_tier,
                "single_company": agg["company_count"] == 1,
            }
        )

    # 3. 指数分层聚合（按 metadata["tiers"] 规范顺序）
    index_tiers = []
    for tier in metadata["tiers"]:
        group = by_tier.get(tier, [])
        agg = _aggregate_group(group, lifetimes)
        rates = [lifetimes[c["code"]]["hit_rate"] for c in group if lifetimes[c["code"]]["D"] > 0]
        zero_numeric = sum(1 for c in group if lifetimes[c["code"]]["numeric_plan_count"] == 0)
        index_tiers.append(
            {
                "tier": tier,
                "company_count": agg["company_count"],
                "companies_with_D": agg["companies_with_D"],
                "zero_numeric_companies": zero_numeric,
                "total_items": agg["total_items"],
                "Q": agg["Q"],
                "D": agg["D"],
                "H": agg["H"],
                "hit_rate": agg["hit_rate"],
                "equal_weight_hit_rate": sum(rates) / len(rates) if rates else None,
                "numeric_rate": agg["numeric_rate"],
                "directional_rate": agg["directional_rate"],
                "unverified_rate": agg["unverified_rate"],
            }
        )

    # 4. 计划主题聚合 + 5. 待核实成因拆分（精确守恒全局条目数与 Q/D/H）
    execution_years_set = set(metadata["execution_years"])
    topic_acc: dict[str, Counter[str]] = {name: Counter() for name in _TOPIC_ORDER}
    uv_acc: Counter[str] = Counter()
    for comp in companies:
        for entry in comp["ledgers"]:
            if entry["execution_year"] not in execution_years_set:
                continue
            for item in entry["items"]:
                topic = classify_topic(item)
                bucket = topic_acc[topic]
                bucket["total"] += 1
                if item.get("target_type") == "数值":
                    bucket["numeric"] += 1
                status = item["status"]
                if status == "待核实":
                    bucket["unverified"] += 1
                    uv_acc[classify_unverified_reason(item)] += 1
                elif status == "方向性":
                    bucket["directional"] += 1

                outcomes: list[str] = []
                if (
                    item.get("target_type") == "数值"
                    and item.get("counts_in_summary")
                    and item.get("evaluation")
                    and item["evaluation"].get("is_expired")
                ):
                    if item["evaluation"]["kind"] == "group":
                        progress = item.get("progress") or evaluate(item)
                        outcomes.extend(p["status"] for p in progress["parts"])
                    else:
                        outcomes.append(status)
                if "maturity" in item and item.get("due_year") in execution_years_set:
                    outcomes.append(maturity_result(item)["status"])
                bucket["Q"] += len(outcomes)
                bucket["D"] += sum(s in ("达标", "未达标") for s in outcomes)
                bucket["H"] += outcomes.count("达标")

    topics = []
    for name in _TOPIC_ORDER:
        bucket = topic_acc[name]
        total = bucket["total"]
        d = bucket["D"]
        h = bucket["H"]
        topics.append(
            {
                "topic": name,
                "total_items": total,
                "numeric_rate": bucket["numeric"] / total if total else None,
                "Q": bucket["Q"],
                "D": d,
                "H": h,
                "hit_rate": h / d if d else None,
                "unverified_rate": bucket["unverified"] / total if total else None,
                "directional_rate": bucket["directional"] / total if total else None,
            }
        )

    total_unverified = sum(uv_acc.values())
    unverified_reasons = [
        {
            "reason": reason,
            "count": uv_acc[reason],
            "share": uv_acc[reason] / total_unverified if total_unverified else 0.0,
        }
        for reason in _UNVERIFIED_REASON_ORDER
    ]

    # 6. 四年累计合并口径预览
    eligible_companies = sorted(
        (c for c in companies if lifetimes[c["code"]]["ranking_eligible"]),
        key=lambda c: (-lifetimes[c["code"]]["hit_rate"], -lifetimes[c["code"]]["D"], c["code"]),
    )
    eligible_rate_counts = Counter(lifetimes[c["code"]]["hit_rate"] for c in eligible_companies)
    top_delivery: list[dict[str, Any]] = []
    for i, comp in enumerate(eligible_companies[:8]):
        lt = lifetimes[comp["code"]]
        tied = i > 0 and lt["hit_rate"] == lifetimes[eligible_companies[i - 1]["code"]]["hit_rate"]
        pos = top_delivery[-1]["position"] if tied else i + 1
        top_delivery.append(
            {
                "code": comp["code"],
                "name": comp["name"],
                "industry_name": comp["industry_name"],
                "sector_name": comp["sector_name"],
                "position": pos,
                "hit_rate": lt["hit_rate"],
                "H": lt["H"],
                "D": lt["D"],
                "Q": lt["Q"],
                "years_with_D": lt["years_with_D"],
                "tied_count": eligible_rate_counts[lt["hit_rate"]],
                "archetype": lt["archetype"],
            }
        )

    low_candidates = sorted(
        (
            c
            for c in companies
            if lifetimes[c["code"]]["D"] >= 4
            and lifetimes[c["code"]]["hit_rate"] is not None
            and lifetimes[c["code"]]["hit_rate"] < 1.0
        ),
        key=lambda c: (lifetimes[c["code"]]["hit_rate"], -lifetimes[c["code"]]["D"], c["code"]),
    )
    low_rate_counts = Counter(lifetimes[c["code"]]["hit_rate"] for c in low_candidates)
    low_delivery = [
        {
            "code": comp["code"],
            "name": comp["name"],
            "industry_name": comp["industry_name"],
            "sector_name": comp["sector_name"],
            "hit_rate": lifetimes[comp["code"]]["hit_rate"],
            "H": lifetimes[comp["code"]]["H"],
            "D": lifetimes[comp["code"]]["D"],
            "Q": lifetimes[comp["code"]]["Q"],
            "missed": lifetimes[comp["code"]]["D"] - lifetimes[comp["code"]]["H"],
            "years_with_D": lifetimes[comp["code"]]["years_with_D"],
            "tied_count": low_rate_counts[lifetimes[comp["code"]]["hit_rate"]],
            "archetype": lifetimes[comp["code"]]["archetype"],
        }
        for comp in low_candidates[:8]
    ]

    archetype_counts = {
        key: sum(1 for lt in lifetimes.values() if lt["archetype"] == key)
        for key in _ARCHETYPE_ORDER
    }
    downgrade_ge_2 = [c for c in companies if lifetimes[c["code"]]["downgrade_years"] >= 2]
    downgrade_all_4 = sorted(
        (c for c in companies if lifetimes[c["code"]]["downgrade_years"] >= 4),
        key=lambda c: c["code"],
    )
    lifetime_previews = {
        "ranking_eligible_count": len(eligible_companies),
        "top_delivery": top_delivery,
        "low_delivery": low_delivery,
        "directional_only_count": archetype_counts["directional_only"],
        "zero_numeric_count": sum(1 for lt in lifetimes.values() if lt["numeric_plan_count"] == 0),
        "archetype_counts": archetype_counts,
        "consistent_downgrades": {
            "ge_2_years_count": len(downgrade_ge_2),
            "all_4_years_count": len(downgrade_all_4),
            "all_4_years_companies": [
                {
                    "code": c["code"],
                    "name": c["name"],
                    "industry_name": c["industry_name"],
                    "downgrade_years": lifetimes[c["code"]]["downgrade_years"],
                    "real_shift_years": lifetimes[c["code"]]["real_shift_years"],
                    "hit_rate": lifetimes[c["code"]]["hit_rate"],
                    "H": lifetimes[c["code"]]["H"],
                    "D": lifetimes[c["code"]]["D"],
                }
                for c in downgrade_all_4
            ],
        },
    }

    return {
        "sectors": sectors,
        "industries": industries,
        "index_tiers": index_tiers,
        "topics": topics,
        "unverified_reasons": unverified_reasons,
        "lifetime_previews": lifetime_previews,
    }


def summarize(metadata: dict[str, Any], companies: list[dict[str, Any]]) -> dict[str, Any]:
    """全站与精选包共用统计口径，摘要只从当前范围的明细计算。"""
    markets = []
    for market in MARKETS:
        members = [c for c in companies if c["market"] == market]
        if members or market in ("港股", "美股", "日股"):
            markets.append(dict(id=market, label=market, status="active" if members else "planned",
                                company_count=len(members), industries=sorted({c["industry_name"] for c in members})))

    lifetimes = {c["code"]: compute_company_lifetime(c) for c in companies}
    annual, previews = {}, {}
    counts: Counter[str] = Counter()
    for year in metadata["execution_years"]:
        entries = [(c, entry) for c in companies for entry in c["ledgers"] if entry["execution_year"] == year]
        rows = [entry["stats"] for _, entry in entries]
        for row in rows:
            counts.update(row["status_counts"])
        eligible = sorted(((c, e["stats"]) for c, e in entries if e["stats"]["ranking_eligible"]),
                          key=lambda pair: (-pair[1]["hit_rate"], -pair[1]["D"], pair[0]["code"]))
        annual[str(year)] = dict(annual_summary(rows), total=sum(r["total"] for r in rows),
                                 recorded_count=len(rows), company_count=len(companies), eligible_count=len(eligible))
        rate_counts = Counter(stats["hit_rate"] for _, stats in eligible)
        ranking = []
        ranking_high = []
        for i, (comp, stats) in enumerate(eligible[:5]):
            tied = i > 0 and stats["hit_rate"] == eligible[i - 1][1]["hit_rate"]
            position = ranking[-1]["position"] if tied else i + 1
            ranking.append({"code": comp["code"], "position": position})
            ranking_high.append({
                "code": comp["code"],
                "name": comp["name"],
                "industry_name": comp["industry_name"],
                "position": position,
                "hit_rate": stats["hit_rate"],
                "H": stats["H"],
                "D": stats["D"],
                "Q": stats["Q"],
                "tied_count": rate_counts[stats["hit_rate"]],
            })
        low_candidates = sorted(
            ((comp, stats) for comp, stats in eligible if stats["D"] > stats["H"]),
            key=lambda pair: (pair[1]["hit_rate"], -pair[1]["D"], pair[0]["code"]),
        )
        ranking_low = [
            {
                "code": comp["code"],
                "name": comp["name"],
                "industry_name": comp["industry_name"],
                "hit_rate": stats["hit_rate"],
                "H": stats["H"],
                "D": stats["D"],
                "Q": stats["Q"],
                "missed": stats["D"] - stats["H"],
                "tied_count": rate_counts[stats["hit_rate"]],
            }
            for comp, stats in low_candidates[:5]
        ]
        ranking_meta = {
            "eligible_count": len(eligible),
            "full_score_count": sum(1 for _, stats in eligible if stats["hit_rate"] == 1.0),
            "zero_score_count": sum(1 for _, stats in eligible if stats["hit_rate"] == 0.0),
            "top_tied_count": rate_counts[eligible[0][1]["hit_rate"]] if eligible else 0,
        }

        real_shift_candidates = sorted(
            ((c, entry) for c, entry in entries if is_real_shift(entry.get("target_shift"))),
            key=lambda pair: _shift_sort_key(pair[0], pair[1]),
        )
        selected_shifts: list[dict[str, Any]] = []
        seen_industries: set[str] = set()
        used_codes: set[str] = set()
        for c, entry in real_shift_candidates:
            if c["industry_code"] in seen_industries:
                continue
            selected_shifts.append(dict(code=c["code"], **brief(entry)))
            seen_industries.add(c["industry_code"])
            used_codes.add(c["code"])
            if len(selected_shifts) == 3:
                break
        if len(selected_shifts) < 3:
            for c, entry in real_shift_candidates:
                if c["code"] in used_codes:
                    continue
                selected_shifts.append(dict(code=c["code"], **brief(entry)))
                used_codes.add(c["code"])
                if len(selected_shifts) == 3:
                    break
        previews[str(year)] = {
            "ranking": ranking,
            "ranking_high": ranking_high,
            "ranking_low": ranking_low,
            "ranking_meta": ranking_meta,
            "shifts": selected_shifts,
        }

    summary = dict(company_count=len(companies), report_count=sum(len(c["reports"]) for c in companies),
                   plan_count=sum(len(p["items"]) for c in companies for p in c["plans_by_year"]),
                   ledger_item_count=sum(counts.values()), status_counts={k: counts[k] for k in LEDGER_STATUSES})
    insights = _compute_insights(metadata, companies, lifetimes)
    return dict(metadata, markets=markets, sectors=tree(companies), summary=summary, annual_summary=annual,
                previews=previews, insights=insights, companies=companies)


def brief(entry: dict[str, Any]) -> dict[str, str]:
    return {key: entry["target_shift"][key] for key in ("topic", "summary")}


def shards(payload: dict[str, Any]) -> dict[str, Any]:
    """在线文件路径也是内联包的键。目录保留轮换自选所需的短摘要与累计画像。"""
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
            if is_real_shift(entry.get("target_shift")):
                shifts[year] = brief(entry)
            for item in entry["items"]:
                files[f"search/{year}.json"].append(dict(
                    code=c["code"], **{k: item[k] for k in ("id", "metric", "target", "actual", "status")}))
        directory.append(dict(identity, stats=stats, shifts=shifts, lifetime=compute_company_lifetime(c)))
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
