"""Build an offline acceptance report from the collected evidence."""
import json
import re
from html import escape as e
from itertools import groupby

import fitz

from .common import CACHE, CONFIG, ROOT, pdf_path, save_text
from .sections import INDEX

OUTPUT = ROOT / "reports/年报验收.html"


def links(row, page):
    local = "../" + pdf_path(row).relative_to(ROOT).as_posix()
    return (f'<a href="{local}#page={page}">本地 PDF 第 {page} 页</a> · '
            f'<a href="{e(row["url"])}#page={page}">公开原件</a>')


def quote(row, expression, plan=False):
    if plan:
        pack = json.loads((CACHE / "sections" / (row["announcement_id"] + ".json")).read_text())
        pages = [(n, "\n".join(t for c in items for t, _ in c["lines"]))
                 for n, items in groupby(pack["chunks"], lambda c: c["source_page"])]
    else:
        with fitz.open(pdf_path(row)) as doc:
            pages = [(p.number+1, p.get_text()) for p in doc]
    for page, raw in pages:
        match = re.search(expression, raw, re.S)
        if match:
            return page, match[0], match.groups()
    raise ValueError(f'{row["company"]} {row["year"]} 验收原句未命中')


def vanke_check(records):
    reports = [next(r for r in records if r["code"] == "000002" and r["year"] == year) for year in (2023, 2024)]
    plan = quote(reports[0], r"2024\s*年，本集团现有项目（不含未来新获取项目）计划新开工及复工计容面积\s*([\d,.]+)\s*万平方米；\s*预计项目竣工计容面积\s*([\d,.]+)\s*万平方米。", plan=True)
    result = quote(reports[1], r"2024\s*年开发业务开复工计容面积约\s*([\d,.]+)\s*万平方米，[^。]+?完成年初计划的\s*([\d.]+%)；开发业务竣工计容面积约\s*([\d,.]+)\s*万平方米，[^。]+?完成年初计划的\s*([\d.]+%)。")
    p1, p2 = plan[2]
    a1, rate1, a2, rate2 = result[2]
    for p, a, rate in [(p1, a1, rate1), (p2, a2, rate2)]:
        ratio = float(a.replace(",", "")) / float(p.replace(",", ""))
        if f"{ratio:.1%}" != rate:
            raise ValueError("完成率与公司披露不一致")
    body = '<h2>万科的两项 2024 年计划</h2><p>面积单位为万平方米。展开原句，可逐项对账。</p>'
    body += '<table><thead><tr><th>经营指标</th><th>计划</th><th>实际</th><th>完成率</th></tr></thead><tbody>'
    for name, p, a, rate in [("新开工及复工计容面积",p1,a1,rate1), ("竣工计容面积",p2,a2,rate2)]:
        body += f'<tr><td>{name}</td><td>{p}</td><td>{a}</td><td><b>{rate}</b></td></tr>'
    body += '</tbody></table>'
    for report, (page, raw, _) in zip(reports, [plan, result]):
        body += f'<details><summary>{report["year"]} 年报原句 · 第 {page} 页</summary><blockquote>{e(raw)}</blockquote><p>{links(report,page)}</p></details>'
    return body


def coverage(index):
    body = '<h2>五家公司的年报</h2><p>点公司看各年计划。带更新标记的版本按实际披露日分别列出。</p>'
    for code, name, _ in CONFIG["companies"]:
        rows = [r for r in index if r["code"] == code]
        body += f'<details class="company"><summary>{name} <small>{code}</small></summary>'
        for year in range(CONFIG["first_year"], CONFIG["last_year"]+1):
            versions = [r for r in rows if r["year"] == year]
            if not versions:
                body += f'<p>{year} · 缺少全文</p>'
            for r in versions:
                body += f'<article><h3>{year} <small>{e(r["title"])} · {r["disclosure_date"]} 披露</small></h3>'
                if "error" in r:
                    body += '<p>'+e(r["error"])+'</p></article>'
                    continue
                chunks = json.loads((CACHE / "sections" / (r["announcement_id"] + ".json")).read_text())["chunks"]
                for (kind, title), items in groupby(chunks, lambda c:(c["kind"], c["title"])):
                    group = list(items)
                    first, last = group[0]["source_page"], group[-1]["source_page"]
                    excerpt = "\n".join(t for t,_ in group[0]["lines"])[:320]
                    body += f'<details><summary>{e(title)} <small>第 {first}–{last} 页</small></summary><blockquote>{e(excerpt)}</blockquote><p>{links(r,first)}</p></details>'
                body += '</article>'
        body += '</details>'
    return body


def main():
    index = json.loads(INDEX.read_text())
    count = len({(r["code"],r["year"]) for r in index if "error" not in r})
    try:
        example = vanke_check(index)
    except (StopIteration, ValueError, OSError, RuntimeError) as exc:
        example = f'<h2>万科样例待核对</h2><p>{e(str(exc))}</p>'
        success = False
    else:
        success = True
    template = (ROOT / "src/promise_tracker/report.html").read_text()
    content = f'<h1>年报采集验收</h1><p class="lead">2021–2025 年 · {count} 个公司年度 · {sum("error" not in r for r in index)} 份可定位的年报全文</p>'
    save_text(OUTPUT, template.replace("<!--CONTENT-->", content + example + coverage(index)))
    print(OUTPUT)
    return int(not success or count != len(CONFIG["companies"]) * (CONFIG["last_year"]-CONFIG["first_year"]+1) or any("error" in r for r in index))


if __name__ == "__main__":
    raise SystemExit(main())
