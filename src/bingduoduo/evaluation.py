"""按原句核对输入，复算单项结果。比较用原始精度，舍入只用于展示。"""
from __future__ import annotations

import operator
import re
from decimal import Decimal
from typing import Any

Row = dict[str, Any]
OPS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt}


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text.replace("％", "%").replace("%-", "%～")).replace(",", "")


def matches(text: str, value: Decimal, unit: str) -> bool:
    """匹配完整数值和紧邻单位，允许区间共用单位。"""
    digits = "零一二三四五六七八九十"
    if unit == "%":
        for denominator, numerator in re.findall(r"([一二三四五六七八九十])分之([一二三四五六七八九])", text):
            if value * digits.index(denominator) == digits.index(numerator) * 100:
                return True
    if unit == "名" and value in range(1, 11) and digits[int(value)] + "强" in text:
        return True
    suffix = "(?:名|位)" if unit == "名" else re.escape(unit)
    pattern = rf"(?<![\d.+-])([+-]?\d+(?:\.\d+)?)(?=(?:[-–~～至]\d+(?:\.\d+)?)?{suffix})"
    return any(Decimal(n) == value for n in re.findall(pattern, re.sub(r"(?<=[0-9])-(?=\d)", "～", text)))


def actual_from_quote(item: Row) -> Decimal:
    """直接披露、合并利润表同比或项目表面积，拒绝无来源的换算。"""
    e = item["evaluation"]
    a = Decimal(str(e["actual_value"]))
    quote = item["result_quote"] or ""
    text = compact(quote)
    if not a.is_finite():
        raise ValueError("实绩必须有限")
    if "table_header" in item:
        header = compact(item["table_header"]["quote"])
        cells = quote.split()
        if (e["unit"] != "万平方米" or "单位：平方米" not in header
                or "计划投资占地面积总建筑面积当年新开工面积" not in header
                or len(cells) < 5 or cells[0] != "合计"
                or not re.fullmatch(r"[\d,]+", cells[4])
                or Decimal(cells[4].replace(",", "")) != a * 10000):
            raise ValueError("项目表表头、合计列或面积折算错误")
    elif "合并利润表" in text and "一、营业总收入" in text and e["unit"] == "%":
        income = re.split(r"一、\s*营业总收入", quote)
        amounts = re.findall(r"[+-]?[\d,]+\.\d+", income[-1])
        if len(income) != 2 or len(amounts) != 2 or "营业总收入" not in item["metric"]:
            raise ValueError("需合并利润表同一行两期营业总收入")
        current, prior = (Decimal(x.replace(",", "")) for x in amounts)
        if prior <= 0:
            raise ValueError("基期非正，不推算增速")
        exact = (current - prior) * 100 / prior
        if round(exact, 2) != a:
            raise ValueError("同比与合并利润表复算不一致")
        return exact
    elif not matches(text, a, e["unit"]):
        raise ValueError("实绩原句缺少对应数值或单位")
    if not matches(compact(item["actual"]), a, e["unit"]):
        raise ValueError("实绩摘要与复算输入不符")
    return a


def evaluate(item: Row) -> Row:
    """单项结论、带符号差额和规模进度。"""
    e = item["evaluation"]
    kind, op = e["kind"], e["operator"]
    is_range = kind == "range"
    if is_range:
        low, high = Decimal(str(e["target_min"])), Decimal(str(e["target_max"]))
        if low > high or op not in ("between", ">=", "<="):
            raise ValueError("区间或比较符无效")
    else:
        low = high = Decimal(str(e["target_value"]))
        if op == "between" or (kind in ("rank", "reduction") and op not in ("<", "<=")):
            raise ValueError("比较方向与目标类型不符")
    if not all(x.is_finite() for x in (low, high)):
        raise ValueError("数值必须有限")
    text = compact(item["plan_quote"])
    target = compact(item["target"])
    if not e["unit"].strip() or e["unit"] in ("年", "年度", "月", "日"):
        raise ValueError("日期不能作目标单位")
    if kind == "scale" and e["unit"] in ("%", "个百分点", "名"):
        raise ValueError("百分比、百分点和名次不能计算规模进度")
    if "确保" in target and "争取" in target:
        target = target.split("争取")[0]
    if not all(matches(source, n, e["unit"]) for source in (text, target) for n in (low, high)):
        raise ValueError("计划原句缺少目标值或单位")
    if ("左右" in target or re.search(r"约为?\d", target)) and not e["is_approx"]:
        raise ValueError("约数必须标注")
    if "超过" in target and "不超过" not in target and op != ">":
        raise ValueError("超过属于严格大于")
    if kind == "rank" and (e["unit"] != "名" or low < 1 or int(low) != low):
        raise ValueError("排名必须使用正整数名次")
    if not e["is_expired"]:
        if e["actual_value"] is not None:
            raise ValueError("未到期不能录入最终实绩")
        return {"status": "未到期"}
    if e["actual_value"] is None:
        return {"status": "待核实"}
    exact = actual_from_quote(item)
    if kind == "rank" and (exact < 1 or int(exact) != exact):
        raise ValueError("实绩名次错误")
    line = high if op in ("<=", "<") or (op == "between" and exact > high) else low
    hit = low <= exact <= high if op == "between" else OPS[op](exact, line)
    a = Decimal(str(e["actual_value"]))
    diff = a - line
    label = ("上沿" if line == high and low != high else "下沿") if is_range else (
        "中心值" if e["is_approx"] else "上限" if op.startswith("<") else "目标")
    if kind == "rank":
        direction = "领先" if diff < 0 else "落后"
    else:
        direction = "高于" if diff > 0 else "低于"
    unit = "个百分点" if e["unit"] == "%" else e["unit"]
    delta = format(abs(diff).normalize(), "f")
    detail = f"{direction}{label}{'约' if e['is_approx'] else ''} {delta} {unit}" if diff else f"等于{label}"
    if exact != a and not diff:
        detail = f"按未舍入值{'高于' if exact > line else '低于'}{label}"
    ratio = float(a / line) if kind == "scale" and op.startswith(">") and line > 0 and a >= 0 else None
    return {"status": "达标" if hit else "未达标", "ratio": ratio,
            "difference": float(diff), "detail": detail}


def validate_items(items: list[Row]) -> None:
    roots = {x["id"] for x in items if x["counts_in_summary"]}
    seen = set()
    for x in items:
        status, target, parent = x["status"], x["target_type"], x["parent_id"]
        if (parent is None) != x["counts_in_summary"] or (parent is not None and parent not in roots):
            raise ValueError(f"{x['id']} 明细须关联本公司独立主项且不重复计入")
        if (target == "方向表述") != (status == "方向性"):
            raise ValueError(f"{x['id']} 方向表述只能标方向性")
        if (status == "部分兑现") != ("partial_evidence" in x):
            raise ValueError("部分兑现必须列明多项或分阶段的正反证据")
        if status == "部分兑现":
            proof = x["partial_evidence"]
            if (proof["completed"] not in (x["result_quote"] or "")
                    or proof["missed"] not in proof["quote"] or proof["completed"] == proof["missed"]):
                raise ValueError("须分别引用已完成和未完成事项")
        # 先剔除常见年份、技术版本与建设项目名称，语义归属仍需对照具体子句。
        clause = re.sub(r"\d{4}年|\d+(?:\.\d+)?万吨[^，。、；]{0,8}(?:中心|车间|项目)|"
                        r"[A-Za-z]+\d+(?:\.\d+)?", "", compact(x["plan_quote"]))
        if target == "数值" and not re.search(
            r"\d|[一二三四五六七八九十百千]+(?:分之|强|名|万|亿|个|座)", clause
        ):
            raise ValueError("数值计划必须有原文依据")
        if x["evaluation"] is None:
            if target == "数值" and status not in ("待核实", "未到期"):
                raise ValueError("缺比较规则不能判定数值目标")
            continue
        if target != "数值":
            raise ValueError("仅数值目标允许复算")
        key = (compact(x["metric"]), compact(x["plan_quote"]))
        if parent is None and key in seen:
            raise ValueError("同一目标重复计票")
        if parent is None:
            seen.add(key)
        try:
            if evaluate(x)["status"] != status:
                raise ValueError("状态与复算结论不符")
        except ValueError as exc:
            raise ValueError(f"{x['id']} {exc}") from exc
