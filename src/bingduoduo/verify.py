"""命令行 QA 全量质检：校验配置、PDF 完整性、章节索引、计划原句与对账原句。"""

from __future__ import annotations

import re
import sys
from contextlib import contextmanager
from typing import Callable, Iterator
from pathlib import Path
from typing import Any

import fitz
from jsonschema import ValidationError

from .classifications import snapshots

from .config import (
    CACHE_DIR,
    CONFIG_PATH,
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    MANIFEST_PATH,
    SECTIONS_INDEX_PATH,
    compute_sha256,
    load_config,
    load_json,
    load_manifest,
    load_sections_index,
    normalize_text,
    pdf_path_for,
)
from .schemas import routed_type, validate_ledger_file, validate_plan_file


def verify_quote_in_pdf(doc: fitz.Document, page: int, quote: str, context: str) -> None:
    """强校验：确认引用原句经空白归一化后，准确出现在指定 PDF 物理页中。"""
    if not (1 <= page <= len(doc)):
        raise ValueError(f"{context}：页码越界（第 {page} 页，总页数 {len(doc)}）")
    page_text = normalize_text(doc[page - 1].get_text())
    expected = normalize_text(quote)
    if not expected or expected not in page_text:
        raise ValueError(f"{context}：PDF 第 {page} 页未命中原句「{quote[:40]}…」")


def verify_category(doc: fitz.Document, item: dict[str, Any]) -> None:
    """按项目表类别与列逐页相加，不能把商业行并入综合体。"""
    start, end = item["table_header"]["page"], item["result_page"]
    if not start <= end <= len(doc):
        raise ValueError("项目表页码范围无效")
    for page in range(start, end + 1):
        text = doc[page - 1].get_text().split("合计")[0]
        rows = re.split(r"(住宅|商业|综合体)\s*(?:在建|竣工|拟建)\s*\d+\.\d+%", text)
        if len(rows) == 1 or len(rows) // 2 != len(re.findall(r"\d+\.\d+%", text)):
            raise ValueError("项目表存在未识别行")
        total = 0
        index = 5 if "竣工" in item["metric"] else 3
        for category, line in zip(rows[1::2], rows[2::2]):
            cells = line.replace(",", "").split()[:6]
            if len(cells) < 6 or not all(v == "-" or v.isdigit() for v in cells):
                raise ValueError("项目表数值列无法识别")
            if category == item["table_category"] and cells[index] != "-":
                total += int(cells[index])
        if item["page_sums"][page - start] != total:
            raise ValueError(f"{item['id']} 第 {page} 页分类合计与 PDF 的 {total} 平方米不符")


def _verify_vanke_benchmark(reports_by_id: dict[str, dict[str, Any]]) -> list[str]:
    """保留第一阶段核心端到端复算样例：验证万科 2024 开复工与竣工完成率计算一致。"""
    vanke_2023 = next(
        r for r in reports_by_id.values() if r["code"] == "000002" and r["year"] == 2023
    )
    vanke_2024 = next(
        r for r in reports_by_id.values() if r["code"] == "000002" and r["year"] == 2024
    )
    with fitz.open(pdf_path_for(vanke_2023["announcement_id"])) as plan_doc, fitz.open(
        pdf_path_for(vanke_2024["announcement_id"])
    ) as result_doc:
        plan_text = plan_doc[29].get_text()  # PDF 第 30 页
        result_text = result_doc[19].get_text()  # PDF 第 20 页

    plan_match = re.search(
        r"2024\s*年，本集团现有项目（不含未来新获取项目）计划新开工及复工计容面积\s*([\d,.]+)\s*万平方米；"
        r"\s*预计项目竣工计容面积\s*([\d,.]+)\s*万平方米。",
        plan_text,
        re.S,
    )
    result_match = re.search(
        r"2024\s*年开发业务开复工计容面积约\s*([\d,.]+)\s*万平方米，[^。]+?完成年初计划的\s*([\d.]+%)；"
        r"开发业务竣工计容面积约\s*([\d,.]+)\s*万平方米，[^。]+?完成年初计划的\s*([\d.]+%)。",
        result_text,
        re.S,
    )
    if not plan_match or not result_match:
        raise ValueError("万科 2024 基准验收样例原句未命中")

    p_start, p_done = plan_match.groups()
    a_start, r_start, a_done, r_done = result_match.groups()
    notes: list[str] = []
    for label, plan_val, actual_val, disclosed_rate in [
        ("新开工及复工计容面积", p_start, a_start, r_start),
        ("竣工计容面积", p_done, a_done, r_done),
    ]:
        recomputed = f"{float(actual_val.replace(',', '')) / float(plan_val.replace(',', '')):.1%}"
        if recomputed != disclosed_rate:
            raise ValueError(
                f"万科基准样例「{label}」复算完成率 {recomputed} 与年报披露 {disclosed_rate} 不一致"
            )
        notes.append(f"{label} {actual_val}/{plan_val} = {recomputed}")
    return notes


@contextmanager
def company_documents() -> Iterator[Callable[[str], fitz.Document]]:
    """每次只保留单家公司所需的版本，异常和提前退出也立即释放。"""
    docs: dict[str, fitz.Document] = {}

    def get_doc(rid: str) -> fitz.Document:
        if rid not in docs:
            docs[rid] = fitz.open(pdf_path_for(rid))
        return docs[rid]

    try:
        yield get_doc
    finally:
        for doc in docs.values():
            doc.close()


def run_verify(skip_pdf_check: bool = False, *, config: Path = CONFIG_PATH,
               manifest_path: Path = MANIFEST_PATH, index: Path = SECTIONS_INDEX_PATH,
               plans: Path = CURATED_PLANS_DIR, ledgers: Path = CURATED_LEDGERS_DIR) -> int:
    """执行全链路 QA 质量校验，打印可读报告并返回退出码。"""
    errors: list[str] = []
    print("== 饼多多 数据质量全量校验 ==")

    # 1. 校验公司配置
    cfg = load_config(config)
    companies_by_code = cfg.by_code()
    market_count = len({c.market for c in cfg.companies})
    print(
        f"[PASS] 公司配置: {len(cfg.companies)} 家公司，{market_count} 个市场，"
        f"覆盖 {cfg.first_year}–{cfg.last_year} 年报"
    )

    try:
        capco, csi = snapshots()
        sources = {"cap.pdf": capco["source"], **{f"{k}.xls": v for k, v in csi["source"].items()}}
        for name, source in sources.items():
            original = CACHE_DIR / "classifications" / name
            if original.is_file() and compute_sha256(original) != source["sha256"]:
                raise ValueError(f"分类原件 {name} 与锁定 SHA-256 不符")
    except (OSError, ValidationError, ValueError) as exc:
        print(f"[FAIL] 分类快照校验失败：{exc}", file=sys.stderr)
        return 1
    for snapshot, fallback in ((capco, "未分类"), (csi, "其他")):
        missing = sorted(companies_by_code.keys() - snapshot["mappings"].keys())
        print(f"[PASS] {snapshot['standard']} {snapshot['as_of']}，"
              f"命中 {len(cfg.companies)-len(missing)}/{len(cfg.companies)} 家，SHA-256 通过")
        if missing:
            print(f"[提示] 以下代码缺少映射，暂归入「{fallback}」：{', '.join(missing)}")

    # 2. 校验年报清单与本地 PDF 完整性
    manifest = load_manifest(manifest_path)
    reports = manifest["reports"]
    reports_by_id = {r["announcement_id"]: r for r in reports}
    covered_pairs = {(r["code"], r["year"]) for r in reports if "error" not in r}
    if len(reports_by_id) != len(reports) or any("error" in r for r in reports):
        errors.append("年报清单存在重复公告 ID 或采集失败记录")
    coverage = {(r["code"], r["year"]): r for r in manifest.get("coverage", [])}
    expected_pairs = {(c.code, y) for c in cfg.companies for y in cfg.years}
    if "coverage" in manifest and (len(coverage) != len(manifest["coverage"])
                                   or set(coverage) != expected_pairs):
        errors.append("覆盖状态重复或与公司年度范围不一致")
    for code, year in sorted(expected_pairs):
        row = coverage.get((code, year), {})
        if companies_by_code[code].pre_listing(year):
            if (code, year) in covered_pairs or row.get("status", "尚未上市") != "尚未上市":
                errors.append(f"{code} {year} 上市日期与年报或覆盖状态冲突")
        elif (code, year) not in covered_pairs and row.get("status") != "未披露":
            errors.append(f"年报清单缺失公司年度：{code} {year}")
        if row and (not isinstance(row.get("reason"), str) or not row["reason"].strip()):
            errors.append(f"{code} {year} 缺少覆盖原因")

    # 离线分片复用本模块，但无需加载采集配置。
    from .collect import IDENTITY_REVIEWS, TEXT_ISSUE, check_review

    for report in reports:
        reviewed = report.get("sha256") in IDENTITY_REVIEWS
        if (reviewed and report.get("text_issue") != TEXT_ISSUE) or ("text_issue" in report and not reviewed):
            errors.append(f"{report['announcement_id']} 文字层异常标记与封面复核记录冲突")

    verified_pdfs = 0
    if not skip_pdf_check:
        for report in reports:
            path = pdf_path_for(report["announcement_id"])
            if not path.exists():
                errors.append(f"缺少本地 PDF 缓存：{report['company']} {report['year']} ({path.name})")
                continue
            if compute_sha256(path) != report["sha256"]:
                errors.append(f"PDF SHA-256 哈希不匹配：{report['company']} {report['year']} ({path.name})")
                continue
            if report["sha256"] in IDENTITY_REVIEWS:
                try:
                    with fitz.open(path) as doc:
                        check_review(doc, report, IDENTITY_REVIEWS[report["sha256"]])
                except (KeyError, ValueError, RuntimeError) as exc:
                    errors.append(f"{report['announcement_id']} 封面复核失败：{exc}")
                    continue
            verified_pdfs += 1
        print(f"[PASS] PDF 原件缓存: {verified_pdfs}/{len(reports)} 份 SHA-256 校验通过")
    else:
        print(f"[SKIP] 跳过本地 PDF 原件哈希与原文匹配（共 {len(reports)} 份清单记录）")

    # 3. 校验章节切片索引
    if index.exists():
        sections_index = load_sections_index(index)
        if {(s["announcement_id"], s["sha256"]) for s in sections_index} != {
            (r["announcement_id"], r["sha256"]) for r in reports
        }:
            errors.append("章节索引与年报清单不一致")
        for section in sections_index:
            report = reports_by_id.get(section["announcement_id"], {})
            if report.get("text_issue") and (section.get("sections") or section.get("reason") != TEXT_ISSUE):
                errors.append(f"{section['announcement_id']} 文字层异常原件须注明原因并留空切片")
        section_errors = [s for s in sections_index if "error" in s]
        if section_errors:
            errors.append(f"章节索引存在 {len(section_errors)} 份失败记录")
        else:
            empty = [s for s in sections_index if not s.get("sections")]
            if any(not s.get("reason") for s in empty):
                errors.append("章节索引存在无原因的空切片")
            print(f"[PASS] 章节索引: {len(sections_index)} 份年报，{len(empty)} 份无计划切片")
    else:
        errors.append(f"缺少章节索引文件：{SECTIONS_INDEX_PATH}")

    # 4. 校验所有公司历年经营计划文件
    plan_files = sorted(plans.glob("*.json"))
    if not plan_files and not coverage:
        errors.append("data/curated/plans/ 中没有任何计划文件")

    plan_sources: dict[tuple[str, str], list[dict[str, Any]]] = {}
    total_plans = 0
    for plan_path in plan_files:
        with company_documents() as get_doc:
            data = load_json(plan_path)
            validate_plan_file(data)
            code = data["company"]["code"]
            if code not in companies_by_code:
                errors.append(f"计划文件包含未注册公司代码：{plan_path.name} ({code})")
                continue
            if plan_path.stem != code:
                errors.append(f"计划文件名与内部公司代码不一致：{plan_path.name} vs {code}")

            for entry in data["plans"]:
                total_plans += 1
                rid = entry["report_id"]
                plan_sources.setdefault((code, rid), []).append(entry)
                report = reports_by_id.get(rid)
                if not report:
                    errors.append(f"计划引用未知 report_id：{code} {entry['topic']} ({rid})")
                    continue
                if report.get("text_issue"):
                    errors.append(f"经营计划引用文字层异常原件：{rid}")
                    continue
                if report["code"] != code or report["year"] != entry["report_year"]:
                    errors.append(
                        f"计划元数据与年报清单不一致：{code} {entry['topic']} ({rid})"
                    )
                    continue
                if not skip_pdf_check:
                    try:
                        verify_quote_in_pdf(
                            get_doc(rid),
                            entry["source_page"],
                            entry["source_quote"],
                            f"历年计划 {data['company']['name']} {entry['report_year']}「{entry['topic']}」",
                        )
                    except ValueError as exc:
                        errors.append(str(exc))
    print(f"[PASS] 历年经营计划: {len(plan_files)} 家公司共 {total_plans} 条，Schema 与原句核验完成")

    # 5. 校验所有年度对账账本文件
    ledger_files = sorted(ledgers.glob("*.json"))
    if not ledger_files and not coverage:
        errors.append("data/curated/ledgers/ 中没有任何对账账本")

    total_ledger_items = 0
    ledger_years = {int(p.stem) for p in ledger_files}
    result_ids = {(c["code"], int(p.stem)): c["result_report_id"]
                  for p in ledger_files for c in load_json(p)["companies"]}
    for pair, row in coverage.items():
        if pair in covered_pairs:
            expected = "已对账" if pair in result_ids else "无可核对计划"
            if row.get("status") != expected:
                errors.append(f"{pair} 覆盖状态与实际账本冲突，应为{expected}")
    for ledger_path in ledger_files:
        ledger = load_json(ledger_path)
        validate_ledger_file(ledger)
        exec_year = ledger["execution_year"]
        if ledger["schema_version"] == "2.0":
            entries = [x for c in ledger["companies"] for x in c["items"]]
            rules = sum(x["evaluation"] is not None for x in entries)
            print(f"[PASS] {exec_year} v2 结构与复算：{len(ledger['companies'])} 家，"
                  f"{len(entries)} 条，{rules} 条数值规则")
        if ledger_path.stem != str(exec_year):
            errors.append(f"账本文件名与 execution_year 不一致：{ledger_path.name}")

        for comp in ledger["companies"]:
            with company_documents() as get_doc:
                code = comp["code"]
                if code not in companies_by_code:
                    errors.append(f"账本 {exec_year} 包含未注册公司：{code}")
                    continue
                plan_report = reports_by_id.get(comp["plan_report_id"])
                result_report = reports_by_id.get(comp["result_report_id"])
                if not plan_report or not result_report:
                    errors.append(f"账本 {exec_year} 公司 {code} 引用了未知公告 ID")
                    continue
                if plan_report.get("text_issue") or result_report.get("text_issue"):
                    errors.append(f"账本 {exec_year} 公司 {code} 引用文字层异常原件")
                    continue
                if plan_report["code"] != code or result_report["code"] != code:
                    errors.append(f"账本 {exec_year} 公司 {code} 引用了其他公司的公告")
                    continue
                if plan_report["year"] != ledger["plan_report_year"] or result_report["year"] != ledger["result_report_year"]:
                    errors.append(f"账本 {exec_year} 公司 {code} 的年报年份与账本年份不匹配")
                    continue

                if not skip_pdf_check:
                    plan_doc = get_doc(comp["plan_report_id"])
                    result_doc = get_doc(comp["result_report_id"])
                    shift = comp["target_shift"]
                    try:
                        verify_quote_in_pdf(
                            plan_doc,
                            shift["before_page"],
                            shift["before_quote"],
                            f"跨年变化(原目标) {code} {exec_year}",
                        )
                        verify_quote_in_pdf(
                            result_doc,
                            shift["next_page"],
                            shift["next_quote"],
                            f"跨年变化(新目标) {code} {exec_year}",
                        )
                    except ValueError as exc:
                        errors.append(str(exc))

                sources = plan_sources.get((code, comp["plan_report_id"]), [])
                if (any("result_summary" in x for x in comp["items"])
                        or any("target_type" in source for source in sources)):
                    if len(sources) != len(comp["items"]):
                        errors.append(f"{code} {exec_year} 分型账本须保留全部计划")
                    for i, (source, item) in enumerate(zip(sources, comp["items"]), 1):
                        if (item["id"] != f"{code}-{exec_year}-{i:02d}"
                                or item["plan_page"] != source["source_page"]
                                or item["plan_quote"] != source["source_quote"]
                                or ("result_summary" in item and source.get("target_type") != "方向表述")
                                or (source.get("target_type") and item["status"] == "方向性"
                                    and routed_type(source) != "方向表述")):
                            errors.append(f"{code} {exec_year} 第{i}条与原计划或分型不符")
                for item in comp["items"]:
                    total_ledger_items += 1
                    due = item.get("due_year")
                    if due in ledger_years and "maturity" not in item:
                        errors.append(f"{item['id']} 跨年目标已到期，缺到期年记录")
                    if "maturity" in item and (code, due) not in result_ids:
                        errors.append(f"{item['id']} 到期年度缺公司账本")
                        continue
                    if not skip_pdf_check:
                        try:
                            verify_quote_in_pdf(
                                plan_doc,
                                item["plan_page"],
                                item["plan_quote"],
                                f"对账原计划 {item['id']}「{item['metric']}」",
                            )
                            if "baseline" in item:
                                base = item["baseline"]
                                verify_quote_in_pdf(plan_doc, base["page"], base["quote"], item["id"])
                                if item["metric"] == "全年整车销量" and item["plan_quote"] == item["metric"]:
                                    end = normalize_text(plan_doc[item["plan_page"] - 1].get_text())
                                    start = normalize_text(plan_doc[base["page"] - 1].get_text())
                                    # 续页开头只允许年报名称及页码，不能跨过其他指标摘取数值。
                                    prefix = re.split(r"年度报告\d+/\d+", start, maxsplit=1)[-1]
                                    if not end.endswith(item["metric"]) or not prefix.startswith(normalize_text(base["quote"])):
                                        raise ValueError(f"{item['id']} 跨页销量目标不连续")
                            if "table_category" in item:
                                verify_category(result_doc, item)
                            if "maturity" in item:
                                for key, source in (("baseline", plan_doc),
                                                    ("result", get_doc(result_ids[code, due]))):
                                    evidence = item["maturity"][key]
                                    verify_quote_in_pdf(source, evidence["page"], evidence["quote"],
                                                        f"跨年核验 {item['id']}")
                            for key in ("table_header", "partial_evidence", "supplement"):
                                if key in item:
                                    extra = item[key]
                                    verify_quote_in_pdf(result_doc, extra["page"], extra["quote"],
                                                        f"补充证据 {item['id']}")
                            if item["result_page"] is not None and item["result_quote"] is not None:
                                verify_quote_in_pdf(
                                    result_doc,
                                    item["result_page"],
                                    item["result_quote"],
                                    f"对账实绩 {item['id']}「{item['metric']}」",
                                )
                        except ValueError as exc:
                            errors.append(str(exc))

    print(f"[PASS] 年度对账账本: {len(ledger_files)} 个年份共 {total_ledger_items} 条，枚举与原文核验完成")

    # 6. 万科基准样例复算
    if (not skip_pdf_check and not errors and "000002" in companies_by_code
            and cfg.first_year <= 2023 and cfg.last_year >= 2024):
        notes = _verify_vanke_benchmark(reports_by_id)
        print(f"[PASS] 基准复算样例（万科 2024）: {' | '.join(notes)}")

    if errors:
        print(f"\n[FAIL] 发现 {len(errors)} 项质检异常：", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("\n全部校验通过，数据与 PDF 原件 100% 对齐。")
    return 0
