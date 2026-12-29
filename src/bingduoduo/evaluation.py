"""按原句核对输入，复算单项结果。比较用原始精度，舍入只用于展示。"""
from __future__ import annotations

import operator
import re
from decimal import Decimal
from typing import Any

Row = dict[str, Any]
OPS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt}
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_CELL = rf"(?:[+-]?{_NUMBER}|\({_NUMBER}\))"
_INDICATOR_ROW = re.compile(
    r"(?P<label>[\u4e00-\u9fffA-Za-z、]+(?:[ \t]+[\u4e00-\u9fffA-Za-z、]+)*)"
    r"[ \t]+(?P<unit>亿吨|万吨|吨|亿元|万元|元|万套|亿千瓦时|GW|MW|%)"
    rf"[ \t]+(?P<first>{_CELL})(?:[ \t]+{_CELL})*"
)


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text.replace("％", "%").replace("%-", "%～")).replace(",", "")


# 路由只看数值相邻的指标或比较词。数量词不能独立触发，避免枚举、年号和产品型号。
_AMOUNT = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万亿]+)"
_INTERVAL = rf"[+-]?{_AMOUNT}(?:[-—–~～至到]{_AMOUNT})?"
_UNIT = (
    r"(?:%|个百分点|倍|成|(?:十亿|百万|千|万亿|万|亿)?"
    r"(?:元(?:/吨)?|美元|吨(?:标煤|LCE)?|公斤|斤|桶(?:油当量)?|立方米|立方英尺|平方米|公里|千瓦时?|GW[hH]?|MW|mm|TEU|t/t"
    r"|辆|架次|人次?|艘|台|套|家|座|间|处|户|批次|头|款|件|支|股|场|部|条|项|个|笔|次|店))"
)
_METRIC = (
    r"(?:营收|收入|营业额|销售额?|利润|成本|费用|预算|投资(?:额|计划)?|投入|支出|资金|产值|产量|销量|销售量"
    r"|出货量|发电量|装机(?:容量)?|产能|产钢量|周转量|吞吐量|面积|数量|规模|人数|门店|用户数"
    r"|占比|占有率|份额|比例|增幅|降幅|增速|率|强度|厚度|目标|完工量|开店|新开(?:酒店|门店))"
)
_COMPARISON = (
    r"(?:不低于|不高于|不超过|不少于|至少|超过?|突破|大于|小于|高于|低于|达到|增至|降至|控制在"
    r"|增长|增加|提高|提升|下降|减少|削减|降低|上浮|下调|新增|再增|新开|新建|投产|完成|实现|[≥≤<>])"
)
_QUANTIFIED = re.compile(
    rf"(?:{_METRIC}(?:（[^（）。，；]{{1,12}}）)?(?:同比|环比)?(?:为|达|约为?|预计|计划|暂定为|在|：)?"
    rf"|{_COMPARISON}(?:约|近|人民币)?|(?:计划生产|计划加工)[\u4e00-\u9fff]{{1,8}}?约?){_INTERVAL}{_UNIT}"
    r"(?=[，。；、）”或和及并至与]|（含）|以补充|以上|以下|以内|左右|上下|(?:的)?增长|目标|门店|直营店|客户|网点|专利|订单|人民币|$)"
    rf"|{_INTERVAL}{_UNIT}(?:以上|以下|以内|左右|上下)(?=[，。；、）”]|$)"
    rf"|{_INTERVAL}吨/人[·•]年"
    rf"|(?:营收|营业目标|收入|销售额|利润)(?:超|超过|突破|达到)?{_INTERVAL}亿(?=[，。；的]|$)"
    rf"|(?:超|超过|突破){_INTERVAL}亿的?营业目标"
    rf"|(?:确保|保持|做到){_INTERVAL}%(?:以上|以下)?(?:员工|订单|覆盖|完成|达标)"
)
# 名次和中文比例自身带比较语义，仍需对应排名、增减或指标语境。
_QUANTIFIED_WORDS = re.compile(
    rf"(?:行业|世界|全国|全球|排名|位列|跻身|进入)[“「]?(?:前{_AMOUNT}|{_AMOUNT}强|第{_AMOUNT}名)"
    rf"|(?:双|两|[高中低]个?十?)位数(?:的)?(?:稳健)?(?:增长|增幅|下降|降幅)"
    rf"|{_METRIC}(?:同比)?(?:翻番|翻倍|{_AMOUNT}分之{_AMOUNT})"
    rf"|{_COMPARISON}{_AMOUNT}分之{_AMOUNT}"
)


def has_quantity(text: str) -> bool:
    """只给明确量化的目标升档。项目名中的产能规格和枚举口号均不足以认定目标。"""
    clause = compact(text)
    return bool(_QUANTIFIED.search(clause) or _QUANTIFIED_WORDS.search(clause))


# 冻结已入账数值项的原有词法门禁（含表格、续页和无复算的待核实项）。
# 它只校验原文是否含数量线索，不参与计划升档，不能用路由结果替代证据或复算。
_LEDGER_NOISE = re.compile(
    r"^(?:[（(]\d+[）)]|\d+[、．]|\d+\.(?!\d))|(?<![\d.])\d+[）)](?=[\u4e00-\u9fff])|(?<=：)\d+、"
    r"|(?<!\d)(?:19|20)\d{2}年|二[〇零][〇零一二三四五六七八九]{2}年|十[四五]五"
    r"|\d+周年|\d+大技术路线|[一二两三四五六七八九十]+个(?:方面|重点工作|方向|环节|关键维度|维度|原则|业务方向|市场)"
    r"|三项(?:制度改革|重点工作)|四个重点(?=来)|\d+年以上长账龄|[0-9]{4}计划[”」]"
    r"|每一个|一批(?!次)|一体化|一企一策|新一轮|一流|[一二三四五六七八九十]+级(?:市场|区域|机构)"
    r"|(?<![\d.])(?:[2-6]G(?![Ww瓦])|3D|Wi-?Fi[4-9]|GPT-?\d+(?:\.\d+)?|V\d+(?:\.\d+)+)"
    r"|(?<![\d.])\d+(?:\+\d+)*\+N|[“「]\d+\+\d+[”」]"
    r"|(?:平台|港口|战略|模式|体系|版本|产品|方案|工厂|制造|数字化)\d+\.0(?=[，。；、”」和与]|战略|模式|时代|升级|版|$)"
    r"|(?<![\d.])\d+\.0(?=版|战略|模式|时代|升级|[”」])|(?:^|(?<=[，、/]))[23]\.0(?=[，、/]|$)"
    r"|[A-Za-z]{2,}\d{3,}(?=品牌|[”」]|[\u4e00-\u9fff]{1,4}啤酒)|(?<![A-Za-z])[A-Z]\d+(?=[，。；、]|$)"
    r"|[A-Z]\d+[A-Z]\d+[A-Z](?![Ww])|R\d{3}[a-z]|(?:中区|东区|、)\d+K(?=、|选冶|工艺)"
    r"|(?<=[一-龥])\d{2}(?=及以上产品|产品的档次|作为百亿大单品|[一-龥]酒为发展基准线|、[一-龥]{2}\d+产品的档次)|作为百亿大单品"
    r"|(?<=构建了全国)\d+(?=多家门店网络的基础上)|\d+\.\d+mm(?=超薄)|\d+G-?PON"
    r"|(?:[089][05]后)(?=及|和|世代|群体)|0糖(?=轻卡|饮料)"
    r"|\d+代(?=高压|技术|产品)|[“「]\d+(?=[^\d，。]{0,6}(?:科技战略|技改项目|双一))",
    re.IGNORECASE,
)
_LEDGER_NUMBER = re.compile(
    r"\d|前[一二三四五六七八九十百]+(?!年|月|季度|期)|双位数|两位数|[高中低]个?十?位数|翻番|翻倍|过亿|破万亿|[零〇一二两三四五六七八九十百千万亿半]+"
    r"(?:分之|成(?!为|长)|倍|强|名|万|亿|个|座|台|家|条|吨|套|项|千瓦|公里|平方米|元|艘|辆|人|处|间|批次|款|笔|次|桶|店|种|件|%|个百分点)"
)


def _double_digit_growth(item: Row) -> bool:
    """仅将明确要求保持两位数增长的同一收入指标按 10% 下限比较。"""
    rule = item.get("evaluation") or {}
    if (rule.get("kind"), rule.get("operator"), rule.get("unit"), rule.get("target_value")) != (
        "growth", ">=", "%", 10
    ):
        return False
    metric = re.fullmatch(r"(营业总?收入)(?:增长率|增速)", item["metric"])
    if not metric:
        return False
    phrase = metric[1] + r"(?:继续|持续)?保持两位数的?(?:稳健)?增长"
    return all(re.search(r"(?:^|[：，。；])(?:\d{4}年)?(?:公司)?" + phrase + r"(?:[。；]|$)",
                         compact(item[key])) for key in ("plan_quote", "target"))


def matches(text: str, value: Decimal, unit: str, *, metric: str | None = None) -> bool:
    """按原始列界核对指标表，普通引文匹配紧邻单位或区间共用单位。"""
    # 目标表、完成情况表均以本期目标或实绩开列。后列可能是上年值、完成率或增减幅，
    # 不能任选一个数过线，也不能先 compact 将相邻数字合并。
    row = _INDICATOR_ROW.fullmatch(text.strip().replace("％", "%"))
    if row:
        if row["unit"] != unit or (metric is not None and compact(row["label"]) != compact(metric)):
            return False
        cell = row["first"].replace(",", "")
        amount = -Decimal(cell[1:-1]) if cell.startswith("(") else Decimal(cell)
        return amount == value
    text = compact(text)
    digits = "零一二三四五六七八九十"
    if unit == "倍" and value == 1 and "增加一倍" in text:
        return True
    text = text.replace(unit + "-", unit + "～")
    if unit == "%":
        for denominator, numerator in re.findall(r"([一二三四五六七八九十])分之([一二三四五六七八九])", text):
            if value * digits.index(denominator) == digits.index(numerator) * 100:
                return True
    if unit == "名" and value in range(1, 11) and digits[int(value)] + "强" in text:
        return True
    suffix = "(?:名|位)" if unit == "名" else re.escape(unit)
    pattern = rf"(?<![\d.+-])([+-]?\d+(?:\.\d+)?)(?=(?:[-–~～至]\d+(?:\.\d+)?)?{suffix})"
    return any(Decimal(n) == value for n in re.findall(pattern, re.sub(r"(?<=[0-9])-(?=\d)", "～", text)))


def _amount(text: str, unit: str) -> Decimal:
    amounts = re.findall(r"(\d+(?:\.\d+)?)" + re.escape(unit), compact(text))
    if len(amounts) != 1:
        raise ValueError("换算引文须含唯一同单位金额")
    return Decimal(amounts[0])


def maturity_result(item: Row) -> Row:
    """以两期年末余额之差复算削减额，原账仍按当年观察日记录。"""
    maturity, rule = item["maturity"], item["evaluation"]
    unit = rule["unit"]
    base, end = (_amount(maturity[k]["quote"], unit) for k in ("baseline", "result"))
    actual = base - end
    if actual != Decimal(str(maturity["actual_value"])) or rule["operator"] != ">=":
        raise ValueError("净削减额与期初期末金额不符")
    status = "达标" if actual >= Decimal(str(rule["target_value"])) else "未达标"
    if status != maturity["status"] or not matches(compact(maturity["actual"]), actual, unit):
        raise ValueError("跨年到期结论不符")
    return dict(maturity, status=status)


def _production_actual(item: Row, header: str) -> Decimal:
    """产量指引表逐行核对产品与两期列序，只用当年列，吨转万吨不舍入。"""
    year = int(item["id"].split("-")[1])
    period = r"(全年产量|产量、实物贸易量)"
    columns = re.fullmatch(rf"主要产品(单位)?{year}年{period}{year-1}年\2(同比变动(?:（%）)?)?", header)
    offset = item["result_page"] - item["table_header"]["page"]
    if not columns or offset != 0 or item["evaluation"]["kind"] != "range":
        raise ValueError("产量表须核对表头、当年列和同页产品行")
    unit = item["evaluation"]["unit"]
    suffix = r"\s+[+-]?\d+(?:\.\d+)?%?" if columns[3] else ""
    label = re.escape(compact(item["metric"]))
    units = r"(万吨|吨)" if columns[1] else r"（(万吨|吨)）"
    row = re.fullmatch(rf"(.+?)\s+({_NUMBER})\s+{_NUMBER}{suffix}", item["result_quote"].strip(), re.S)
    match = row and re.fullmatch(label + units, compact(row[1]))
    if not row or not match or (match[1] != unit and (match[1], unit) != ("吨", "万吨")):
        raise ValueError("产量表产品、单位或列数不符")
    return Decimal(row[2].replace(",", "")) / (1 if match[1] == unit else 10000)


def _expense_actual(item: Row, header: str) -> Decimal:
    """合并利润表按附注列和年度列取值，期间费用逐项保留正负号。"""
    year = int(item["id"].split("-")[1])
    expected = f"合并利润表{year}年1—12月单位：元币种：人民币项目附注{year}年度{year-1}年度"
    metric = item["metric"]
    rule = item["evaluation"]
    if (header != expected or item["table_header"]["page"] != item["result_page"]
            or metric not in compact(item["plan_quote"]) or rule["kind"] != "scale"
            or rule["unit"] != "亿元" or rule["operator"] != (">=" if metric == "营业收入" else "<=")):
        raise ValueError("合并利润表口径、单位或期次错误")
    labels = ("销售费用", "管理费用", "研发费用", "财务费用") if metric == "期间费用" else ("其中：" + metric,)
    row = rf"(?:七、\d+\s+)?([+-]?{_NUMBER})\s+[+-]?{_NUMBER}"
    pattern = r"\s+".join(label + r"\s+" + row for label in labels)
    cells = re.fullmatch(pattern, item["result_quote"].strip())
    if not cells:
        raise ValueError("合并利润表缺少对应项目或两期金额")
    return sum(Decimal(x.replace(",", "")) for x in cells.groups()) / 100000000


def table_actual(item: Row) -> Decimal:
    """按不同表头识别当期列，明细加总另由 verify 逐页核验。"""
    header = compact(item["table_header"]["quote"]).replace(":", "：")
    quote = item["result_quote"]
    unit = item["evaluation"]["unit"]
    same_page = item["result_page"] == item["table_header"]["page"]
    if item["metric"] == "营业收入增长率" and unit == "%":
        values = re.fullmatch(rf"营业收入\s+({_NUMBER})\s+({_NUMBER})\s+([+-]?{_NUMBER})", quote.strip())
        if (not same_page or header != "科目本期数上年同期数变动比例（%）" or not values
                or item["evaluation"]["kind"] != "growth" or "营业收入" not in item["plan_quote"]):
            raise ValueError("营业收入变动比例列不符")
        current, prior, rate = (Decimal(v.replace(",", "")) for v in values.groups())
        if prior <= 0 or round((current - prior) * 100 / prior, 2) != rate:
            raise ValueError("营业收入增长率与两期金额不符")
        return rate
    if item["metric"] == "研发投入" and unit == "亿元":
        value = re.fullmatch(rf"研发投入合计\s+({_NUMBER})", quote.strip())
        if (not same_page or header != "研发投入情况表√适用□不适用单位：元币种：人民币"
                or "研发投入" not in item["plan_quote"] or not value or item["evaluation"]["kind"] != "scale"
                or item["evaluation"]["operator"] != ">="):
            raise ValueError("研发投入表头或合计行不符")
        return Decimal(value[1].replace(",", "")) / 100000000
    if item["metric"] == "资本支出" and unit == "亿元人民币":
        year = int(item["id"].split("-")[1])
        years = "".join(str(y) + "年" for y in range(year - 2, year + 1))
        years = years.translate(str.maketrans("0123456789", "零一二三四五六七八九"))
        title = f"以下表格列示了过去三年公司实际发生的资本支出：截至十二月三十一日止年度{years}（百万元人民币）"
        row = re.fullmatch(rf"合计\s+{_NUMBER}\s+{_NUMBER}\s+({_NUMBER})", quote.strip())
        if (not same_page or header != title or not row or item["evaluation"]["operator"] != "between"
                or "资本支出" not in item["plan_quote"]):
            raise ValueError("资本支出表头、年份或合计行不符")
        return Decimal(row[1].replace(",", "")) / 100
    if item["metric"] in ("营业收入", "营业成本", "期间费用") and header.startswith("合并利润表"):
        return _expense_actual(item, header)
    if header.startswith("主要产品"):
        return _production_actual(item, header)
    if item["metric"] == "主营业务收入增速" and unit == "%":
        # 只取收入同比列，排除相邻毛利率和成本同比列。
        if (header != "主营业务分产品情况分产品营业收入营业成本毛利率（%）营业收入比上年增减（%）"
                      "营业成本比上年增减（%）毛利率比上年增减（%）"
                or item["table_header"]["page"] != item["result_page"]
                or "主营业务收入" not in compact(item["plan_quote"])
                or item["evaluation"]["kind"] != "growth"):
            raise ValueError("主营业务收入同比列或口径错误")
        row = re.fullmatch(rf"合计\s+{_NUMBER}\s+{_NUMBER}\s+[-+]?{_NUMBER}\s+"
                           rf"([-+]?{_NUMBER})\s+[-+]?{_NUMBER}\s+(?:增加|减少){_NUMBER}\s*个\s*百分点",
                           quote.strip())
        if not row:
            raise ValueError("主营业务合计行列数错误")
        return Decimal(row[1].replace(",", ""))
    if item["metric"] == "利润总额" and unit == "亿元":
        identity = re.fullmatch(r"\d{6}-(\d{4})-\d+", item["id"])
        if not identity or item["evaluation"]["kind"] != "scale":
            raise ValueError("合并利润总额缺少执行年或规模规则")
        year = int(identity[1])
        expected = f"合并利润表{year}年1—12月单位：元币种：人民币项目附注{year}年度{year - 1}年度"
        row = re.fullmatch(rf"四、利润总额（亏损总额以“－”号填列）\s+([+-]?{_NUMBER})\s+[+-]?{_NUMBER}",
                           quote.strip())
        if (not row or header != expected or "利润总额" not in compact(item["plan_quote"])
                or item["result_page"] - item["table_header"]["page"] not in (0, 1)):
            raise ValueError("合并利润总额表头或本期金额错误")
        return Decimal(row[1].replace(",", "")) / 100000000
    if "合并利润表" in header and "单位：元" in header and unit == "亿元":
        label = "五、净利润" if "净利润" in item["metric"] else "一、营业总收入"
        values = re.findall(r"[-+]?[\d,]+\.\d+", quote)
        if compact(quote).startswith(label) and len(values) == 2:
            return Decimal(values[0].replace(",", "")) / 100000000
        raise ValueError("合并利润表本期金额错误")
    if unit != "万平方米":
        raise ValueError("面积单位错误")
    cells = quote.replace(",", "").split()
    completed = "竣工" in item["metric"]
    if "单位：平方米" in header and "计划投资占地面积总建筑面积当年新开工面积" in header:
        index = 6 if completed else 4
        if "table_category" in item:
            if (not item["parent_id"] or item["table_category"] not in item["metric"]
                    or "期末在建面积当年竣工面积" not in header):
                raise ValueError("分类汇总缺少主项或对应列")
            if len(item.get("page_sums", [])) != item["result_page"] - item["table_header"]["page"] + 1:
                raise ValueError("缺少逐页分类合计")
            return Decimal(sum(item["page_sums"])) / 10000
    elif "单位：平方米" in header and "可售容积率面积" in header and completed:
        index = 5
    elif "开工计容面积（㎡）累计开工计容面积（㎡）" in header and "竣工计容面积（㎡）" in header:
        index = 6 if completed else 4
    else:
        raise ValueError("无法识别项目表表头及单位")
    if len(cells) <= index or cells[0] not in ("合计", "全部项目合计") or not cells[index].isdigit():
        raise ValueError("项目表缺少对应合计列")
    return Decimal(cells[index]) / 10000


def calculated_actual(item: Row) -> Decimal:
    text = compact(item["result_quote"])
    unit = item["evaluation"]["unit"]
    method = item.get("calculation")
    if method == "sum" and unit == "座":
        counts = re.findall(r"(\d+)座", text)
        if len(counts) == 2:
            return sum(map(Decimal, counts), Decimal(0))
    if method == "share" and unit == "%" and "supplement" in item:
        numerator = _amount(item["supplement"]["quote"], "亿元")
        denominator = _amount(text, "亿元")
        if denominator > 0:
            return numerator * 100 / denominator
    if method == "relative_decline" and unit == "%":
        rates = re.search(r"(\d+(?:\.\d+)%)，截至报告期末公司平均融资成本为(\d+(?:\.\d+)%)"
                          r"，较上年末下降(\d+(?:\.\d+)?)个百分点", text)
        if rates:
            prior, current, delta = (Decimal(v.rstrip("%")) for v in rates.groups())
            if prior > 0 and prior - current == delta:
                return delta * 100 / prior
    if "included_cities" in item and unit == "%":
        cities = re.findall(r"(?m)^\s*\d+\s*\n\s*([\u4e00-\u9fff]+)\s*\n", item["result_quote"])
        included = set(item["included_cities"])
        if cities and included <= set(cities) and f"获得{len(cities)}个" in text:
            return Decimal(sum(c in included for c in cities) * 100) / len(cities)
    raise ValueError("复算依据不足或单位不匹配")


def group_result(item: Row) -> Row:
    """并列产品在原条目内逐项二判，不为整组另投一票。"""
    parts = item["evaluation"]["parts"]
    outcomes = []
    expired = item["evaluation"]["is_expired"]
    for part in parts:
        if part["is_expired"] != expired or expired != (part["actual_value"] is not None):
            raise ValueError("组合项到期与实绩不一致")
        label = part["label"]
        # 不允许将另一产品、外销量或自用量的数字拿来过线。
        for key, field in (("plan_quote", "target_min" if part["kind"] == "range" else "target_value"),
                           ("result_quote", "actual_value")):
            if key == "result_quote" and not expired:
                continue
            clause = compact(item[key] or "").partition(label)[2]
            first = re.search(r"\d+(?:\.\d+)?", clause)
            if not first or Decimal(first.group()) != Decimal(str(part[field])):
                raise ValueError("分产品数值与对应子句不符")
        outcomes.append(dict(label=label, **evaluate(dict(item, evaluation=part))))
    if len({p["label"] for p in parts}) != len(parts):
        raise ValueError("产品重复计入")
    if not expired:
        return dict(status="未到期", parts=outcomes)
    hits = sum(p["status"] == "达标" for p in outcomes)
    status = "达标" if hits == len(parts) else "部分兑现" if hits else "未达标"
    return dict(status=status, parts=outcomes, detail=f"{len(parts)} 项中 {hits} 项达标")


def actual_from_quote(item: Row) -> Decimal:
    """直接披露、合并利润表同比或项目表面积，拒绝无来源的换算。"""
    e = item["evaluation"]
    a = Decimal(str(e["actual_value"]))
    quote = item["result_quote"] or ""
    text = compact(quote)
    if not a.is_finite():
        raise ValueError("实绩必须有限")
    exact = a
    if _double_digit_growth(item):
        # 同一句可能另有净利润增速，必须从收入金额紧随的同比子句取值。
        label = re.sub(r"(?:增速|增长率)$", "", item["metric"])
        rate = re.search(label + r"\d+(?:\.\d+)?亿元[，、]?同比增长(\d+(?:\.\d+)?)%", text)
        if not rate or Decimal(rate[1]) != a:
            raise ValueError("缺少同口径收入同比增速")
    if item["metric"] == "组件出货量" and e["unit"] == "GW" and "MW" in text:
        if "组件" not in item["plan_quote"] or "出货量" not in item["plan_quote"] or "table_header" in item:
            raise ValueError("须引用同口径组件出货计划与当年合计")
        year = item["id"].split("-")[1]
        amount = re.fullmatch(rf"{year}年合计组件出货量为?(\d+)MW。?", text)
        if not amount or Decimal(amount[1]) != a * 1000:
            raise ValueError("出货量须按当年合计从 MW 换算至 GW")
    elif "table_header" in item:
        if table_actual(item) != a:
            raise ValueError("表格折算错误")
    elif "calculation" in item or "included_cities" in item:
        exact = calculated_actual(item)
        if round(exact, 2) != a:
            raise ValueError("实绩与引文复算不一致")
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
    elif not matches(quote, a, e["unit"], metric=item["metric"]):
        raise ValueError("实绩原句缺少对应数值或单位")
    if not matches(compact(item["actual"]), a, e["unit"]):
        raise ValueError("实绩摘要与复算输入不符")
    return exact


def _plan_amount(text: str, metric: str, unit: str) -> str:
    """仅补足营业目标中紧邻数值的人民币省写，不用于实绩或一般数量。"""
    if unit != "亿元" or not re.fullmatch(r"(?:[“「]十[四五]五[”」])?营业(?:收入|目标|额)", metric):
        return text
    return re.sub(r"(?<![\d.])((?:超过?|突破)\s*\d+(?:\.\d+)?\s*亿)(?=\s*的?营业目标)", r"\1元", text)


def _plan_evidence(item: Row) -> str:
    """有独立表头或次页续句时绑定执行年、行名与单位，原引文保持不变。"""
    rule, metric, quote = item["evaluation"], item["metric"], item["plan_quote"]
    base = item.get("baseline")
    if base and compact(quote) == metric == "全年整车销量":
        continuation = compact(base["quote"])
        if (base["page"] != item["plan_page"] + 1 or rule["unit"] != "万辆" or rule["operator"] != ">"
                or not re.fullmatch(r"超过\d+(?:\.\d+)?万辆", continuation)):
            raise ValueError("销量与次页续句不符")
        return continuation
    if rule["kind"] == "range" and compact(item.get("table_header", {}).get("quote", "")).startswith("主要产品"):
        unit = rule["unit"]
        line = compact(quote)
        if base:
            year = int(item["id"].split("-")[1])
            title = f"主要产品{year}年生产指引（万吨）"
            if unit != "万吨" or base["page"] != item["plan_page"] or compact(base["quote"]) != title:
                raise ValueError("生产指引单位或期次不符")
            line = line.removeprefix(title)
        else:
            if not line.startswith(compact(metric) + unit):
                raise ValueError("生产指引行名或单位不符")
            line = line.replace(compact(metric) + unit, compact(metric), 1)
        values = re.fullmatch(re.escape(compact(metric)) + r"(\d+(?:\.\d+)?)[-～](\d+(?:\.\d+)?)", line)
        if (not values or rule["operator"] != ">=" or
                [Decimal(v) for v in values.groups()] != [Decimal(str(rule[k])) for k in ("target_min", "target_max")]):
            raise ValueError("生产指引产品或区间不符")
        return f"{values[1]}～{values[2]}{unit}"
    return _plan_amount(quote, metric, rule["unit"])


def evaluate(item: Row) -> Row:
    """单项结论、带符号差额和规模进度。"""
    e = item["evaluation"]
    if e["kind"] == "group":
        return group_result(item)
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
    target = compact(item["target"])
    if not e["unit"].strip() or e["unit"] in ("年", "年度", "月", "日"):
        raise ValueError("日期不能作目标单位")
    if kind == "scale" and e["unit"] in ("%", "个百分点", "名"):
        raise ValueError("百分比、百分点和名次不能计算规模进度")
    if "确保" in target and "争取" in target:
        target = target.split("争取")[0]
    if not _double_digit_growth(item) and not all(
        matches(_plan_evidence(item), n, e["unit"], metric=item["metric"])
        and matches(_plan_amount(target, item["metric"], e["unit"]), n, e["unit"]) for n in (low, high)
    ):
        raise ValueError("计划原句缺少目标值或单位")
    if ("左右" in target or re.search(r"约为?\d", target)) and not e["is_approx"]:
        raise ValueError("约数必须标注")
    if op != ">" and (("超过" in target and "不超过" not in target)
                      or (e["unit"] == "亿元" and re.search(r"(?<!不)超\d+(?:\.\d+)?亿(?:元)?的?营业目标", target))):
        raise ValueError("超过属于严格大于")
    if kind == "rank" and (e["unit"] != "名" or low < 1 or int(low) != low):
        raise ValueError("排名必须使用正整数名次")
    if not e["is_expired"]:
        if e["actual_value"] is not None:
            raise ValueError("未到期不能录入最终实绩")
        return {"status": "未到期"}
    if "reference_area" in item:
        reference = Decimal(str(item["reference_area"]))
        if (e["actual_value"] is not None or table_actual(item) != reference
                or not matches(compact(item["actual"]), reference, e["unit"])):
            raise ValueError("局部合计不符或误用为全年实绩")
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
    by_id = {x["id"]: x for x in items}
    seen = set()
    for x in items:
        status, target, parent = x["status"], x["target_type"], x["parent_id"]
        if (parent is None) != x["counts_in_summary"] or (parent is not None and parent not in roots):
            raise ValueError(f"{x['id']} 明细须关联本公司独立主项且不重复计入")
        if "table_category" in x and (not parent or by_id[parent]["plan_quote"] != x["plan_quote"]
                or ("竣工" in by_id[parent]["metric"]) != ("竣工" in x["metric"])
                or "面积" not in by_id[parent]["metric"]):
            raise ValueError("面积分项须关联同一计划的对应总面积")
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
        clause = compact(x["plan_quote"])
        if x["evaluation"] and x["evaluation"]["kind"] != "group":
            clause = compact(_plan_evidence(x))
        clause = re.sub(r"\d+(?:\.\d+)?万吨[^，。、；]{0,8}(?:中心|车间|项目)", "", clause)
        if target == "数值" and not _LEDGER_NUMBER.search(_LEDGER_NOISE.sub(" ", clause)):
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
