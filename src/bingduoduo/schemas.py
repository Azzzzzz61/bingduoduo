"""数据 Schema 与状态口径枚举校验。"""

from __future__ import annotations

from typing import Any

from jsonschema import validate

MARKETS: tuple[str, ...] = ("A股", "港股", "美股", "日股", "欧股")
CAP_TIERS: tuple[str, ...] = ("大盘", "中盘", "小盘")

# 对账条目合法状态枚举（顺序即展示优先级）
LEDGER_STATUSES: tuple[str, ...] = (
    "达标",
    "部分兑现",
    "未达标",
    "待核实",
    "方向性",
    "未到期",
)

# 具有明确量化或可核实兑现结论的状态集合（必须提供结果页码与原句）
RESOLVED_OUTCOME_STATUSES: frozenset[str] = frozenset({"达标", "部分兑现", "未达标"})

# 状态口径定义（同时导出给前端展示，保证单一事实来源）
STATUS_DEFINITIONS: list[dict[str, str]] = [
    {
        "key": "达标",
        "label": "达标",
        "group": "resolved",
        "short_desc": "达到或超过原定目标",
        "description": "存在同口径披露的实际结果，且达到或超过上年年报提出的年度目标。",
    },
    {
        "key": "部分兑现",
        "label": "部分兑现",
        "group": "resolved",
        "short_desc": "低于原定目标或仅部分完成",
        "description": "存在同口径披露的实际结果，但完成值低于原定目标，或仅完成了计划中的部分子项。",
    },
    {
        "key": "未达标",
        "label": "未达标",
        "group": "resolved",
        "short_desc": "明确未达成原定目标",
        "description": "存在明确反向结果或同口径实绩证明目标未达成（如要求压降费用但实际上升）。",
    },
    {
        "key": "方向性",
        "label": "方向性口号",
        "group": "qualitative",
        "short_desc": "未设具体数字或验收阈值",
        "description": "原计划仅作定性表态（如“跑赢大势”“高品质交付”），缺少可客观核对的数值或验收标准。",
    },
    {
        "key": "待核实",
        "label": "待核实",
        "group": "pending",
        "short_desc": "年报未披露同口径实数或口径不明",
        "description": "次年年报未披露相同口径的实际数据，或原计划未界定统计范围/分母，暂无法直接判定。",
    },
    {
        "key": "未到期",
        "label": "未到期",
        "group": "pending",
        "short_desc": "跨多年目标尚未到验收期",
        "description": "原计划期限跨越多年度，在当前观察的年度报告期时尚未到达承诺截止时间。",
    },
]

_NON_EMPTY_STR = {"type": "string", "minLength": 1}
_PAGE_NUM = {"type": "integer", "minimum": 1}
_CODE_STR = {"type": "string", "pattern": "^[0-9]{6}$"}
_REPORT_ID_STR = {"type": "string", "pattern": "^[0-9]+$"}

COMPANIES_CONFIG_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["first_year", "last_year", "disclosures_until", "companies"],
    "additionalProperties": False,
    "properties": {
        "first_year": {"type": "integer", "minimum": 2000},
        "last_year": {"type": "integer", "minimum": 2000},
        "disclosures_until": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
        "companies": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["code", "name", "org_id", "exchange", "industry", "market", "cap_tier"],
                "additionalProperties": False,
                "properties": {
                    "code": _CODE_STR,
                    "name": _NON_EMPTY_STR,
                    "org_id": _NON_EMPTY_STR,
                    "exchange": {"type": "string", "enum": ["sse", "szse", "bse"]},
                    "industry": _NON_EMPTY_STR,
                    "market": {"type": "string", "enum": list(MARKETS)},
                    "cap_tier": {"type": "string", "enum": list(CAP_TIERS)},
                },
            },
        },
    },
}

PLAN_FILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["schema_version", "company", "plans"],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"type": "string", "const": "1.0"},
        "company": {
            "type": "object",
            "required": ["code", "name"],
            "additionalProperties": False,
            "properties": {
                "code": _CODE_STR,
                "name": _NON_EMPTY_STR,
            },
        },
        "plans": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": [
                    "report_year",
                    "planning_year",
                    "report_id",
                    "topic",
                    "plan_summary",
                    "source_page",
                    "source_quote",
                ],
                "additionalProperties": False,
                "properties": {
                    "report_year": {"type": "integer", "minimum": 2000},
                    "planning_year": {"type": "integer", "minimum": 2001},
                    "report_id": _REPORT_ID_STR,
                    "topic": _NON_EMPTY_STR,
                    "plan_summary": _NON_EMPTY_STR,
                    "source_page": _PAGE_NUM,
                    "source_quote": _NON_EMPTY_STR,
                },
            },
        },
    },
}

LEDGER_FILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "schema_version",
        "execution_year",
        "plan_report_year",
        "result_report_year",
        "companies",
    ],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"type": "string", "const": "1.0"},
        "execution_year": {"type": "integer", "minimum": 2001},
        "plan_report_year": {"type": "integer", "minimum": 2000},
        "result_report_year": {"type": "integer", "minimum": 2001},
        "companies": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": [
                    "code",
                    "plan_report_id",
                    "result_report_id",
                    "score",
                    "target_shift",
                    "items",
                ],
                "additionalProperties": False,
                "properties": {
                    "code": _CODE_STR,
                    "plan_report_id": _REPORT_ID_STR,
                    "result_report_id": _REPORT_ID_STR,
                    "score": {
                        "anyOf": [
                            {"type": "null"},
                            {
                                "type": "object",
                                "required": ["value", "methodology"],
                                "properties": {
                                    "value": {"type": "number"},
                                    "methodology": _NON_EMPTY_STR,
                                    "note": {"type": "string"},
                                },
                            },
                        ]
                    },
                    "target_shift": {
                        "type": "object",
                        "required": [
                            "topic",
                            "summary",
                            "question",
                            "before_page",
                            "before_quote",
                            "next_page",
                            "next_quote",
                        ],
                        "additionalProperties": False,
                        "properties": {
                            "topic": _NON_EMPTY_STR,
                            "summary": _NON_EMPTY_STR,
                            "question": _NON_EMPTY_STR,
                            "before_page": _PAGE_NUM,
                            "before_quote": _NON_EMPTY_STR,
                            "next_page": _PAGE_NUM,
                            "next_quote": _NON_EMPTY_STR,
                        },
                    },
                    "items": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "required": [
                                "id",
                                "metric",
                                "target",
                                "actual",
                                "status",
                                "plan_page",
                                "plan_quote",
                                "result_page",
                                "result_quote",
                            ],
                            "additionalProperties": False,
                            "properties": {
                                "id": _NON_EMPTY_STR,
                                "metric": _NON_EMPTY_STR,
                                "target": _NON_EMPTY_STR,
                                "actual": _NON_EMPTY_STR,
                                "status": {"type": "string", "enum": list(LEDGER_STATUSES)},
                                "plan_page": _PAGE_NUM,
                                "plan_quote": _NON_EMPTY_STR,
                                "result_page": {"anyOf": [_PAGE_NUM, {"type": "null"}]},
                                "result_quote": {"anyOf": [_NON_EMPTY_STR, {"type": "null"}]},
                            },
                        },
                    },
                },
            },
        },
    },
}


def validate_companies_config(data: dict[str, Any]) -> None:
    """校验 config/companies.json 结构与年份逻辑。"""
    validate(instance=data, schema=COMPANIES_CONFIG_SCHEMA)
    if data["first_year"] > data["last_year"]:
        raise ValueError("配置错误：first_year 不能大于 last_year")
    codes = [c["code"] for c in data["companies"]]
    if len(codes) != len(set(codes)):
        raise ValueError("配置错误：存在重复的公司代码")


def validate_plan_file(data: dict[str, Any]) -> None:
    """校验单个公司历年计划文件（data/curated/plans/{code}.json）。"""
    validate(instance=data, schema=PLAN_FILE_SCHEMA)
    for item in data["plans"]:
        if item["planning_year"] != item["report_year"] + 1:
            raise ValueError(
                f"计划年份不一致：{data['company']['name']}「{item['topic']}」"
                f"report_year={item['report_year']}, planning_year={item['planning_year']}"
            )


def validate_ledger_file(data: dict[str, Any]) -> None:
    """校验年度对账文件（data/curated/ledgers/{year}.json）及业务一致性约束。"""
    validate(instance=data, schema=LEDGER_FILE_SCHEMA)
    exec_year = data["execution_year"]
    if data["plan_report_year"] != exec_year - 1 or data["result_report_year"] != exec_year:
        raise ValueError(
            f"账本年份关系错误：execution_year={exec_year} 应对应 "
            f"plan_report_year={exec_year - 1}, result_report_year={exec_year}"
        )

    seen_codes: set[str] = set()
    seen_item_ids: set[str] = set()
    for comp in data["companies"]:
        code = comp["code"]
        if code in seen_codes:
            raise ValueError(f"账本 {exec_year} 存在重复公司代码：{code}")
        seen_codes.add(code)

        for item in comp["items"]:
            item_id = item["id"]
            if item_id in seen_item_ids:
                raise ValueError(f"账本 {exec_year} 存在重复条目 ID：{item_id}")
            seen_item_ids.add(item_id)

            has_page = item["result_page"] is not None
            has_quote = item["result_quote"] is not None
            if has_page != has_quote:
                raise ValueError(f"条目 {item_id}（{item['metric']}）的结果页码与原句必须同时为空或同时存在")

            if item["status"] in RESOLVED_OUTCOME_STATUSES and not has_page:
                raise ValueError(
                    f"条目 {item_id}（{item['metric']}）状态为「{item['status']}」，但缺少次年年报实绩证据"
                )
