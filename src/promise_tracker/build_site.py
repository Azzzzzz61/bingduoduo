"""Validate the 2024 pilot ledger against the original filings and build browser data."""
import json
import re
from pathlib import Path

import fitz
from jsonschema import validate

from .common import MANIFEST, ROOT, pdf_path, save_text

DEST = ROOT / "bingduoduo/dist/data.js"
DATA = ROOT / "data/processed"
CHANGES = {
    "000002": ("现有项目开竣工", "现有项目的开复工计划由 1,071.8 万平方米降至 668.8 万平方米，竣工计划也由 2,205.7 万平方米降至 1,414.6 万平方米。",
               "下一年压缩开复工规模时，现有项目的交付节奏会怎样变化？"),
    "600048": ("投资与工程", "下一年度的直接投资计划由 3,350 亿元降至 2,010 亿元，新开工计划由 1,800 万平方米降至 800 万平方米。",
               "房地产及相关产业直接投资的实际发生额，是否沿用制定计划时的统计范围？"),
    "001979": ("行业目标", "连续两份计划都提出行业“五强”，计划段落仍未说明按哪项指标排名。",
               "公司披露的销售排名，能否代表制定“五强”目标时采用的排名口径？"),
    "601155": ("商业运营与吾悦项目", "下一年度的商业运营收入目标从 125 亿元提高到 140 亿元。开业目标从 12 座变为 5 座，两份年报对委托管理项目的表述也有变化。",
               "新开业与承接既有商场运营分别贡献了多少座？两年能否按相同范围比较？"),
    "002244": ("销售与排名", "销售目标从“1,000 亿元以上”改为“1,000 亿元左右”，全国份额则从 1% 改为 1% 以上。",
               "公司怎样界定“左右”的容许偏差？全国份额采用哪个市场销售额作分母？"),
}
TEXT = {"type": "string", "minLength": 1}
PAGE = {"type": "integer", "minimum": 1}
FIELDS = {k: TEXT for k in ("code", "metric", "target", "actual", "status", "plan_quote")}
FIELDS.update(plan_page=PAGE, result_page={"anyOf": [PAGE, {"type": "null"}]},
              result_quote={"anyOf": [TEXT, {"type": "null"}]})


def check_quote(doc, page, quote):
    if not (1 <= page <= len(doc)):
        raise ValueError(f"PDF page out of range: {page}")
    normalize = lambda s: re.sub(r"\s+", "", s)
    if normalize(quote) not in normalize(doc[page-1].get_text()):
        raise ValueError(f"PDF p.{page}: quote mismatch: {quote[:55]}")


def main():
    inventory = json.loads((DATA / "plan_inventory.json").read_text())
    reports = {r["announcement_id"]: r for r in json.loads(MANIFEST.read_text())["reports"]}
    ledger = []
    for name in ("two", "three"):
        ledger.extend(json.loads((DATA / f"ledger_{name}.json").read_text()))
    validate(ledger, {"type":"array","items":{"type":"object","properties":FIELDS,
             "required":list(FIELDS),"additionalProperties":False}})
    companies = []
    for code, (topic, change, question) in CHANGES.items():
        old, new = sorted((x for x in inventory if x["code"] == code and x["topic"] == topic
                          and x["report_year"] in (2023,2024)), key=lambda x:x["report_year"])
        plan, result = [reports[x["report_id"]] for x in [old, new]]
        rows = [r for r in ledger if r["code"] == code]
        if not rows:
            raise ValueError(f"Missing ledger for {code}")
        with fitz.open(pdf_path(plan)) as before, fitz.open(pdf_path(result)) as after:
            for r in rows:
                check_quote(before, r["plan_page"], r["plan_quote"])
                if bool(r["result_page"]) != bool(r["result_quote"]):
                    raise ValueError(f"Incomplete outcome evidence: {r['metric']}")
                if r["result_page"]:
                    check_quote(after,r["result_page"],r["result_quote"])
                elif r["status"] in ("达标","部分兑现","未达标"):
                    raise ValueError(f"Missing outcome: {r['metric']}")
            check_quote(before,old["source_page"],old["source_quote"])
            check_quote(after,new["source_page"],new["source_quote"])
        companies.append(dict(code=code,name=plan["company"],plan_url=plan["url"],result_url=result["url"],
                              change=change,question=question,before_page=old["source_page"],before_quote=old["source_quote"],
                              next_page=new["source_page"],next_quote=new["source_quote"],rows=rows))
    save_text(DEST, "window.PILOT = "+json.dumps(companies,ensure_ascii=False,indent=2)+";\n")


if __name__ == "__main__":
    main()
