"""Render the reviewed plan inventory and verify each excerpt against its original PDF."""
import json
from html import escape
from itertools import groupby

import fitz
from jsonschema import validate

from .common import ROOT, pdf_path, save_text
from .preview import links
from .sections import INDEX

FIELDS = {
    "company": {"type": "string", "minLength": 1},
    "code": {"type": "string", "pattern": "^[0-9]{6}$"},
    "report_year": {"type": "integer"}, "planning_year": {"type": "integer"},
    "topic": {"type": "string", "minLength": 1}, "plan_summary": {"type": "string", "minLength": 1},
    "report_id": {"type": "string", "pattern": "^[0-9]+$"},
    "source_page": {"type": "integer", "minimum": 1}, "source_quote": {"type": "string", "minLength": 1},
}


def main():
    rows = json.loads((ROOT / "data/processed/plan_inventory.json").read_text())
    validate(rows, {"type": "array", "items": {"type": "object", "properties": FIELDS,
            "required": list(FIELDS), "additionalProperties": False}})
    reports = {r["announcement_id"]: r for r in json.loads(INDEX.read_text())}
    out = ["<h1>五家房企的经营计划</h1><p>2021–2025 年报 · 按执行年份浏览。两年期及更长期限在条目内注明。采用首次披露版本。</p>"]
    for company, group in groupby(rows, lambda x: x["company"]):
        out.append(f"<h2>{escape(company)}</h2>")
        for rid, items in groupby(group, lambda x: x["report_id"]):
            r = reports[rid]
            y = r["year"]
            out.append(f'<details class="company"><summary>{y+1} 年计划 <small>来自 {y} 年报</small></summary>')
            with fitz.open(pdf_path(r)) as doc:
                for x in items:
                    p = x["source_page"]
                    if (x["source_quote"] not in doc[p-1].get_text() or x["code"] != r["code"]
                            or x["report_year"] != y or x["planning_year"] != y+1 or company != r["company"]):
                        raise ValueError(x["topic"])
                    out.append(f'<article><h3>{escape(x["topic"])}</h3><p>{escape(x["plan_summary"])}</p>'
                               f'<details><summary>查看原句 · 第 {p} 页</summary><blockquote>{escape(x["source_quote"])}</blockquote>'
                               f'<p>{links(r,p)}</p></details></article>')
            for s in r["sections"]:
                if s["kind"] == "project_table":
                    out.append(f'<p><b>项目明细</b>　{escape(s["title"])}（第 {s["first"]}–{s["last"]} 页）　{links(r,s["first"])}</p>')
            out.append("</details>")
    template = (ROOT / "src/promise_tracker/report.html").read_text().replace("房地产开发 · 年报采集验收","五家房企经营计划清单")
    save_text(ROOT / "reports/五家房企经营计划.html", template.replace("<!--CONTENT-->", "\n".join(out)))


if __name__ == "__main__":
    main()
