"""数据 Schema 与状态口径枚举校验。"""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import date
from typing import Any

from .evaluation import has_quantity, maturity_result, validate_items

from jsonschema import Draft202012Validator

MARKETS: tuple[str, ...] = ("A股", "港股", "美股", "日股", "欧股")

# 对账条目合法状态枚举（展示顺序以 STATUS_DEFINITIONS 为准）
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
        "short_desc": "符合目标要求",
        "description": "按相同标准比较，实际结果符合目标要求。",
        "extraction_rule": "同口径实绩满足目标条件。",
    },
    {
        "key": "部分兑现",
        "label": "部分兑现",
        "group": "resolved",
        "short_desc": "部分完成、部分未完成",
        "description": "有证据表明，部分目标已完成，部分未完成。",
        "extraction_rule": "多项或分阶段目标中，有证据确认部分完成、部分未完成。",
    },
    {
        "key": "未达标",
        "label": "未达标",
        "group": "resolved",
        "short_desc": "实际结果未达到目标要求",
        "description": "实际结果未达到目标要求，即使差距较小也按原标准判断。",
        "extraction_rule": "实绩未通过验收线，单项差一点也记未达标。",
    },
    {
        "key": "方向性",
        "label": "方向性计划",
        "group": "qualitative",
        "short_desc": "计划说明了方向",
        "description": "计划说明了方向，未列出可核对的完成标准。",
        "extraction_rule": "原计划仅作定性表态，未给出可核对的数字或验收标准（如“跑赢大势”）。",
    },
    {
        "key": "待核实",
        "label": "待核实",
        "group": "pending",
        "short_desc": "判断依据不足",
        "description": "目标明确，现有证据不足以判断是否完成。",
        "extraction_rule": "原计划有具体事项或数字，但次年年报未按同口径披露实际结果，暂无法判定。",
    },
    {
        "key": "未到期",
        "label": "未到期",
        "group": "pending",
        "short_desc": "目标尚未到期",
        "description": "截至该年末，目标尚未到期。",
        "extraction_rule": "跨多年期目标在当前年报观察期内尚未到达承诺截止时间。",
    },
]

TARGET_TYPES = ("数值", "可验事项", "方向表述")
DEFERRED_SUMMARY = "方向性计划，未作逐条实绩核对"


# 以可观察的经营结果、工程节点或交付对象为准。单独的“交付”“验收”常指流程或能力。
_OUTCOME = re.compile(
    r"(?:收入|营收|利润|销量|产量|销售额|门店数量?)(?:实现|保持|持续|继续|同比|较上年|稳定|稳健|有较大的|快速)*"
    r"(?:增长|提升)(?=[，。；、与和]|目标|的同时|$)"
    r"|(?:收入|营收|利润|销量|产量|销售额)(?:增速|增幅|降幅)(?:达到|高于|低于|超过|快于|为)"
    r"|(?:收入|营收|利润(?:总额)?|销量|产量|销售额|负债率)(?:不低于|不超过|高于|低于)(?:去年|上年|同期|行业|同行)"
    r"|(?:同比|环比)(?:增长|提升|下降)(?=[，。；、]|$)|正增长(?=[，。；、]|$)"
    r"|实现销售(?:和市场份额)?(?:快速)?增长(?=[，。；和]|列为|$)|扭亏为盈|(?:实现|确保)扭亏(?=[，。；]|$)"
)
_MILESTONE = re.compile(
    r"(?:建成投产|建成投用|投产达产|竣工投产|启动建设|分拆上市|新品上市|早建成早投产|量产与配套交付)"
    r"|(?:项目|工程|基地|工厂|厂房|生产线|产线|机组|装置|矿|系统|平台|产品|新药|适应症|订单|合同|设备|车辆|船舶)"
    r"的?(?:按期|如期|正式|全面|顺利|完成|通过|实现|配套|建成|建设)?"
    r"(?:投产|投运|开工|竣工|建成|获批|验收|上线|投用|交付)(?=[，。；、和及与]|以及|建设|运营|运行|使用|$)"
    r"|(?:开工建设|上线|交付)[^，。；、]{1,12}(?:项目|工程|系统|平台|设备|产品|订单|船舶)(?=[，。；、]|$)"
    r"|(?:完成|实现|确保|通过|按期|如期|正式)(?:投产|投运|开工|竣工|验收|上线|投用|交付)(?=[，。；、]|$)"
    r"|设立合资公司|(?:设立|新建)[^，。；]{1,12}(?:中心|产品线|专区|大区|公司|基地)(?=[，。；和的]|$)"
    r"|推出[^，。；]{0,8}员工持股计划"
    r"|完成[^，。；]{0,20}(?:工程|项目|建设|改造|收购|并购|注册|转让|交割|审批|交付|验收|研发)"
    r"(?=[，。；、和及与]|任务|$)"
)


def routed_type(plan: dict[str, Any]) -> str | None:
    """只允许明确且无硬指标的方向表述延期。旧计划缺分型时继续逐条核对。"""
    kind = plan.get("target_type")
    if kind != "方向表述":
        return kind
    clause = re.sub(r"\s+", "", plan["source_quote"])
    if has_quantity(clause):
        return "数值"
    if _OUTCOME.search(clause) or _MILESTONE.search(clause):
        return "可验事项"
    return kind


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
                "required": ["code", "name", "org_id", "exchange", "market"],
                "additionalProperties": False,
                "properties": {
                    "code": _CODE_STR,
                    "name": _NON_EMPTY_STR,
                    "org_id": _NON_EMPTY_STR,
                    "exchange": {"type": "string", "enum": ["sse", "szse", "bse"]},
                    "listed_date": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},
                    "market": {"type": "string", "enum": list(MARKETS)},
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
                    "locked": {"type": "boolean"},
                    "report_year": {"type": "integer", "minimum": 2000},
                    "planning_year": {"type": "integer", "minimum": 2001},
                    "report_id": _REPORT_ID_STR,
                    "topic": _NON_EMPTY_STR,
                    "plan_summary": _NON_EMPTY_STR,
                    "source_page": _PAGE_NUM,
                    "source_quote": _NON_EMPTY_STR,
                    "target_type": {"enum": list(TARGET_TYPES)},
                    "target_type_source": {"const": "backfill"},
                },
                "if": {"required": ["target_type_source"]},
                "then": {"required": ["target_type"]},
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
                                "locked": {"type": "boolean"},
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


LEDGER_V2_SCHEMA = deepcopy(LEDGER_FILE_SCHEMA)
LEDGER_V2_SCHEMA["properties"]["schema_version"]["const"] = "2.0"
_company = LEDGER_V2_SCHEMA["properties"]["companies"]["items"]["properties"]
_company["score"] = {"type": "null"}
_item = _company["items"]["items"]
_evidence = {
    "type": "object", "additionalProperties": False, "required": ["page", "quote"],
    "properties": {"page": _PAGE_NUM, "quote": _NON_EMPTY_STR},
}
_partial = deepcopy(_evidence)
_partial["properties"].update(completed=_NON_EMPTY_STR, missed=_NON_EMPTY_STR)
_partial["required"].extend(["completed", "missed"])
_rule = {
    "type": "object", "additionalProperties": False,
    "required": ["kind", "operator", "actual_value", "unit", "is_approx", "is_expired"],
    "properties": {
        "kind": {"enum": ["scale", "range", "growth", "reduction", "rank"]},
        "operator": {"enum": [">=", ">", "<=", "<", "between"]},
        "actual_value": {"type": ["number", "null"]},
        "target_value": {"type": "number"}, "target_min": {"type": "number"},
        "target_max": {"type": "number"}, "unit": _NON_EMPTY_STR,
        "is_approx": {"type": "boolean"}, "is_expired": {"type": "boolean"},
    },
    "if": {"properties": {"kind": {"const": "range"}}},
    "then": {"required": ["target_min", "target_max"], "not": {"required": ["target_value"]}},
    "else": {"required": ["target_value"], "properties": {"target_min": False, "target_max": False}},
}
_part = deepcopy(_rule)
_part["required"].append("label")
_part["properties"].update(label=_NON_EMPTY_STR)
_group = {
    "type": "object", "additionalProperties": False, "required": ["kind", "parts", "is_expired"],
    "properties": {"kind": {"const": "group"}, "is_expired": {"type": "boolean"},
                   "parts": {"type": "array", "minItems": 2, "items": _part}},
}
_item["required"].extend(["target_type", "counts_in_summary", "parent_id", "evaluation"])
_item["properties"].update(
    target_type={"enum": list(TARGET_TYPES)},
    result_summary={"const": DEFERRED_SUMMARY},
    counts_in_summary={"type": "boolean", "default": True},
    parent_id={"anyOf": [_NON_EMPTY_STR, {"type": "null"}]},
    evaluation={"anyOf": [_rule, _group, {"type": "null"}]},
    partial_evidence=_partial, table_header=_evidence, supplement=_evidence,
    baseline=_evidence, reference_area={"type": "number", "minimum": 0},
    page_sums={"type": "array", "minItems": 1, "items": {"type": "integer", "minimum": 0}},
    table_category={"enum": ["住宅", "综合体"]},
    calculation={"enum": ["share", "sum", "relative_decline"]},
    included_cities={"type": "array", "items": _NON_EMPTY_STR, "minItems": 1, "uniqueItems": True},
    due_year={"type": "integer"},
    maturity={
        "type": "object", "additionalProperties": False,
        "required": ["baseline", "result", "actual", "actual_value", "status"],
        "properties": {"baseline": _evidence, "result": _evidence, "actual": _NON_EMPTY_STR,
                       "actual_value": {"type": "number"}, "status": {"enum": ["达标", "未达标"]}},
    },
)


# 仅规范的延期条目允许空字符串。旧数据继续使用成对的 null 或原句与页码。
_item["properties"]["result_quote"] = {"type": ["string", "null"]}
_item.update({
    "if": {"anyOf": [{"required": ["result_summary"]}, {"properties": {"result_quote": {"const": ""}}}]},
    "then": {
        "required": ["result_summary"],
        "properties": {
            "status": {"const": "方向性"}, "target_type": {"const": "方向表述"},
            "actual": {"const": DEFERRED_SUMMARY}, "result_page": {"type": "null"},
            "result_quote": {"const": ""}, "evaluation": {"type": "null"},
            "counts_in_summary": {"const": True}, "parent_id": {"type": "null"},
        },
        "propertyNames": {"enum": [*_item["required"], "result_summary", "locked"]},
    },
})


def _compile_validator(schema: dict[str, Any]) -> Draft202012Validator:
    """模块加载时预编译 Draft 2020-12 校验器，消除重复元 Schema 校验开销。"""
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


_COMPANIES_CONFIG_VALIDATOR = _compile_validator(COMPANIES_CONFIG_SCHEMA)
_PLAN_FILE_VALIDATOR = _compile_validator(PLAN_FILE_SCHEMA)
_LEDGER_FILE_VALIDATOR = _compile_validator(LEDGER_FILE_SCHEMA)
_LEDGER_V2_VALIDATOR = _compile_validator(LEDGER_V2_SCHEMA)


def validate_companies_config(data: dict[str, Any]) -> None:
    """校验 config/companies.json 结构与年份逻辑。"""
    _COMPANIES_CONFIG_VALIDATOR.validate(data)
    if data["first_year"] > data["last_year"]:
        raise ValueError("配置错误：first_year 不能大于 last_year")
    for company in data["companies"]:
        if "listed_date" in company:
            date.fromisoformat(company["listed_date"])
    codes = [c["code"] for c in data["companies"]]
    if len(codes) != len(set(codes)):
        raise ValueError("配置错误：存在重复的公司代码")


def validate_plan_file(data: dict[str, Any]) -> None:
    """校验单个公司历年计划文件（data/curated/plans/{code}.json）。"""
    _PLAN_FILE_VALIDATOR.validate(data)
    origins: dict[str, bool] = {}
    for item in data["plans"]:
        backfill = item.get("target_type_source") == "backfill"
        if origins.setdefault(item["report_id"], backfill) != backfill:
            raise ValueError("同一公告不能混用历史回填和原生分型")
        if backfill and routed_type(item) != item["target_type"]:
            raise ValueError(f"历史回填分型与路由不符：{item['report_id']}「{item['topic']}」")
        if item["planning_year"] != item["report_year"] + 1:
            raise ValueError(
                f"计划年份不一致：{data['company']['name']}「{item['topic']}」"
                f"report_year={item['report_year']}, planning_year={item['planning_year']}"
            )


def validate_ledger_file(data: dict[str, Any]) -> None:
    """校验年度对账文件（data/curated/ledgers/{year}.json）及业务一致性约束。"""
    v2 = data.get("schema_version") == "2.0"
    (_LEDGER_V2_VALIDATOR if v2 else _LEDGER_FILE_VALIDATOR).validate(data)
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
        if v2:
            validate_items(comp["items"])

        for item in comp["items"]:
            if ("result_summary" in item
                    and routed_type(dict(target_type="方向表述", source_quote=item["plan_quote"])) != "方向表述"):
                raise ValueError(f"{item['id']} 含硬指标，禁止延期核对")
            if "due_year" in item or "maturity" in item:
                if (item.get("due_year", 0) <= exec_year or item["status"] != "未到期"
                        or not item["evaluation"] or item["evaluation"]["is_expired"]):
                    raise ValueError("跨年挂账须保留原执行年未到期状态")
                if "maturity" in item:
                    maturity_result(item)
            item_id = item["id"]
            if item_id in seen_item_ids:
                raise ValueError(f"账本 {exec_year} 存在重复条目 ID：{item_id}")
            seen_item_ids.add(item_id)

            has_page = item["result_page"] is not None
            if item["result_quote"] and not item["result_quote"].strip():
                raise ValueError(f"{item_id} 实绩原句不得只有空白")
            has_quote = bool(item["result_quote"])
            if has_page != has_quote:
                raise ValueError(f"条目 {item_id}（{item['metric']}）的结果页码与原句必须同时为空或同时存在")

            if item["status"] in RESOLVED_OUTCOME_STATUSES and not has_page:
                raise ValueError(
                    f"条目 {item_id}（{item['metric']}）状态为「{item['status']}」，但缺少次年年报实绩证据"
                )
