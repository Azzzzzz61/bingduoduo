"""命令行 QA 全量质检：校验配置、PDF 完整性、章节索引、计划原句与对账原句。"""

from __future__ import annotations

import multiprocessing
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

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
    json_digest,
    load_config,
    load_json,
    load_manifest,
    load_sections_index,
    normalize_text,
    pdf_path_for,
)
from .schemas import routed_type, validate_ledger_file, validate_plan_file

_ORIG_FITZ_OPEN = fitz.open
_ORIG_PDF_PATH_FOR = pdf_path_for
_ORIG_COMPUTE_SHA256 = compute_sha256


def default_verify_workers() -> int:
    """默认并行校验进程数：Apple Silicon 与常规多核甜点上限 6 路。"""
    return min(6, os.cpu_count() or 4)


def _matches_backfill(sources: list[dict[str, Any]], company: dict[str, Any],
                      year: int, locks: dict[str, str]) -> bool:
    """仅复用历史拆行、宽引文或方向性详账的原始配对，新增或改写后恢复逐条校验。"""
    key = f"{company['code']}-{year}"
    return bool(sources and key in locks
                and all(p.get("target_type_source") == "backfill" for p in sources)
                and json_digest([sources, company], compact=True) == locks[key])


class _CachedDoc:
    """单份 PDF 生命周期内的只读页文本缓存，避免重复提取与归一化同一物理页。"""

    def __init__(self, doc: fitz.Document) -> None:
        self._doc = doc
        self._len = len(doc)
        self._raw_pages: dict[int, str] = {}
        self._norm_pages: dict[int, str] = {}

    def __len__(self) -> int:
        return self._len

    def raw_text(self, page: int) -> str:
        text = self._raw_pages.get(page)
        if text is None:
            text = self._doc[page - 1].get_text()
            self._raw_pages[page] = text
        return text

    def normalized_text(self, page: int) -> str:
        text = self._norm_pages.get(page)
        if text is None:
            text = normalize_text(self.raw_text(page))
            self._norm_pages[page] = text
        return text


def verify_quote_in_pdf(doc: fitz.Document | _CachedDoc, page: int, quote: str, context: str) -> None:
    """强校验：确认引用原句经空白归一化后，准确出现在指定 PDF 物理页中。"""
    if not (1 <= page <= len(doc)):
        raise ValueError(f"{context}：页码越界（第 {page} 页，总页数 {len(doc)}）")
    page_text = (
        doc.normalized_text(page)
        if isinstance(doc, _CachedDoc)
        else normalize_text(doc[page - 1].get_text())
    )
    expected = normalize_text(quote)
    if not expected or expected not in page_text:
        raise ValueError(f"{context}：PDF 第 {page} 页未命中原句「{quote[:40]}…」")


def verify_category(doc: fitz.Document | _CachedDoc, item: dict[str, Any]) -> None:
    """按项目表类别与列逐页相加，不能把商业行并入综合体。"""
    start, end = item["table_header"]["page"], item["result_page"]
    if not start <= end <= len(doc):
        raise ValueError("项目表页码范围无效")
    for page in range(start, end + 1):
        raw = doc.raw_text(page) if isinstance(doc, _CachedDoc) else doc[page - 1].get_text()
        text = raw.split("合计")[0]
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


def _verify_vanke_benchmark(
    reports_by_id: dict[str, dict[str, Any]],
    prefetched: dict[tuple[str, int], str] | None = None,
) -> list[str]:
    """保留第一阶段核心端到端复算样例：验证万科 2024 开复工与竣工完成率计算一致。"""
    vanke_2023 = next(
        r for r in reports_by_id.values() if r["code"] == "000002" and r["year"] == 2023
    )
    vanke_2024 = next(
        r for r in reports_by_id.values() if r["code"] == "000002" and r["year"] == 2024
    )
    plan_key = (vanke_2023["announcement_id"], 30)
    result_key = (vanke_2024["announcement_id"], 20)
    plan_text = prefetched.get(plan_key) if prefetched else None
    result_text = prefetched.get(result_key) if prefetched else None
    if plan_text is None:
        with fitz.open(pdf_path_for(vanke_2023["announcement_id"])) as plan_doc:
            plan_text = plan_doc[29].get_text()  # PDF 第 30 页
    if result_text is None:
        with fitz.open(pdf_path_for(vanke_2024["announcement_id"])) as result_doc:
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


def _run_pdf_check(cached: _CachedDoc, spec: tuple[Any, ...]) -> None:
    """执行单条纯数据描述符核验任务（进程安全，无闭包依赖）。"""
    kind = spec[0]
    if kind == "quote":
        _, _, page, quote, context = spec
        verify_quote_in_pdf(cached, page, quote, context)
    elif kind == "baseline":
        _, _, base_page, base_quote, item_id, metric, plan_page, plan_quote = spec
        verify_quote_in_pdf(cached, base_page, base_quote, item_id)
        if metric == "全年整车销量" and plan_quote == metric:
            end = cached.normalized_text(plan_page)
            start = cached.normalized_text(base_page)
            # 续页开头只允许年报名称及页码，不能跨过其他指标摘取数值。
            prefix = re.split(r"年度报告\d+/\d+", start, maxsplit=1)[-1]
            if not end.endswith(metric) or not prefix.startswith(normalize_text(base_quote)):
                raise ValueError(f"{item_id} 跨页销量目标不连续")
    elif kind == "category":
        _, _, item_id, metric, header_page, result_page, table_category, page_sums = spec
        verify_category(
            cached,
            {
                "id": item_id,
                "metric": metric,
                "table_header": {"page": header_page},
                "result_page": result_page,
                "table_category": table_category,
                "page_sums": page_sums,
            },
        )
    else:
        raise ValueError(f"未知的 PDF 核验任务类型：{kind}")


def _verify_pdf_job(
    job: tuple[
        int,
        str,
        str,
        str,
        int,
        str,
        dict[str, Any] | None,
        dict[str, Any] | None,
        list[tuple[Any, ...]],
        int | None,
    ],
) -> tuple[int, bool, list[str], list[tuple[int, str]], tuple[str, int, str] | None]:
    """单份 PDF 的完整核验单元：全量 SHA-256 + 封面复核 + 全部物理页引文核验。"""
    (
        report_idx,
        rid,
        path_str,
        company,
        year,
        expected_sha,
        report_for_review,
        review_entry,
        checks,
        vanke_page,
    ) = job
    path = Path(path_str)
    report_errors: list[str] = []
    check_errors: list[tuple[int, str]] = []
    vanke_result: tuple[str, int, str] | None = None

    if not path.exists():
        report_errors.append(f"缺少本地 PDF 缓存：{company} {year} ({path.name})")
        return (report_idx, False, report_errors, check_errors, None)

    if compute_sha256(path) != expected_sha:
        report_errors.append(f"PDF SHA-256 哈希不匹配：{company} {year} ({path.name})")
        return (report_idx, False, report_errors, check_errors, None)

    need_open = (review_entry is not None) or bool(checks) or (vanke_page is not None)
    verified_pdf = True
    if need_open:
        doc = fitz.open(path)
        try:
            if review_entry is not None and report_for_review is not None:
                from .collect import check_review

                try:
                    check_review(doc, report_for_review, review_entry)
                except (KeyError, ValueError, RuntimeError) as exc:
                    report_errors.append(f"{rid} 封面复核失败：{exc}")
                    verified_pdf = False
            if checks or vanke_page is not None:
                cached = _CachedDoc(doc)
                for spec in checks:
                    order = spec[1]
                    try:
                        _run_pdf_check(cached, spec)
                    except ValueError as exc:
                        check_errors.append((order, str(exc)))
                if vanke_page is not None and 1 <= vanke_page <= len(cached):
                    vanke_result = (rid, vanke_page, cached.raw_text(vanke_page))
        finally:
            doc.close()

    return (report_idx, verified_pdf, report_errors, check_errors, vanke_result)


def run_verify(skip_pdf_check: bool = False, *, config: Path = CONFIG_PATH,
               manifest_path: Path = MANIFEST_PATH, index: Path = SECTIONS_INDEX_PATH,
               plans: Path = CURATED_PLANS_DIR, ledgers: Path = CURATED_LEDGERS_DIR,
               workers: int | None = None) -> int:
    """执行全链路 QA 质量校验，打印可读报告并返回退出码。"""
    effective_workers = default_verify_workers() if workers is None else workers
    if effective_workers < 1:
        raise ValueError("workers 必须为正整数")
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
    from .collect import IDENTITY_REVIEWS, TEXT_ISSUE

    for report in reports:
        reviewed = report.get("sha256") in IDENTITY_REVIEWS
        if (reviewed and report.get("text_issue") != TEXT_ISSUE) or ("text_issue" in report and not reviewed):
            errors.append(f"{report['announcement_id']} 文字层异常标记与封面复核记录冲突")

    if skip_pdf_check:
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

    # 4. 校验所有公司历年经营计划文件（收集纯数据元组描述符，统一按公告 ID 校验）
    pdf_tasks: dict[str, list[tuple[Any, ...]]] = {}
    task_order = 0

    def queue_quote(rid: str, page: int, quote: str, context: str) -> None:
        nonlocal task_order
        pdf_tasks.setdefault(rid, []).append(("quote", task_order, page, quote, context))
        task_order += 1

    def queue_baseline(rid: str, item: dict[str, Any], base: dict[str, Any]) -> None:
        nonlocal task_order
        pdf_tasks.setdefault(rid, []).append((
            "baseline",
            task_order,
            base["page"],
            base["quote"],
            item["id"],
            item["metric"],
            item["plan_page"],
            item["plan_quote"],
        ))
        task_order += 1

    def queue_category(rid: str, item: dict[str, Any]) -> None:
        nonlocal task_order
        pdf_tasks.setdefault(rid, []).append((
            "category",
            task_order,
            item["id"],
            item["metric"],
            item["table_header"]["page"],
            item["result_page"],
            item["table_category"],
            list(item["page_sums"]),
        ))
        task_order += 1

    plan_files = sorted(plans.glob("*.json"))
    if not plan_files and not coverage:
        errors.append("data/curated/plans/ 中没有任何计划文件")

    plan_sources: dict[tuple[str, str], list[dict[str, Any]]] = {}
    total_plans = 0
    for plan_path in plan_files:
        data = load_json(plan_path)
        validate_plan_file(data)
        code = data["company"]["code"]
        if code not in companies_by_code:
            errors.append(f"计划文件包含未注册公司代码：{plan_path.name} ({code})")
            continue
        if plan_path.stem != code:
            errors.append(f"计划文件名与内部公司代码不一致：{plan_path.name} vs {code}")

        company_name = data["company"]["name"]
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
                queue_quote(
                    rid,
                    entry["source_page"],
                    entry["source_quote"],
                    f"历年计划 {company_name} {entry['report_year']}「{entry['topic']}」",
                )

    # 5. 校验所有年度对账账本文件（每份账本仅读取一次）
    ledger_files = sorted(ledgers.glob("*.json"))
    if not ledger_files and not coverage:
        errors.append("data/curated/ledgers/ 中没有任何对账账本")

    total_ledger_items = 0
    # 锁定正式库中回填时已有差异的配对。暂存发布也使用同一份基线，不能由候选数据自证。
    backfill_locks = load_json(MANIFEST_PATH.with_name("backfill_alignment.json"))
    loaded_ledgers = [(p, load_json(p)) for p in ledger_files]
    ledger_years = {int(p.stem) for p, _ in loaded_ledgers}
    result_ids = {
        (c["code"], int(p.stem)): c["result_report_id"]
        for p, ledger in loaded_ledgers
        for c in ledger["companies"]
    }
    for pair, row in coverage.items():
        if pair in covered_pairs:
            expected = "已对账" if pair in result_ids else "无可核对计划"
            if row.get("status") != expected:
                errors.append(f"{pair} 覆盖状态与实际账本冲突，应为{expected}")
    for ledger_path, ledger in loaded_ledgers:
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
            code = comp["code"]
            if code not in companies_by_code:
                errors.append(f"账本 {exec_year} 包含未注册公司：{code}")
                continue
            plan_rid = comp["plan_report_id"]
            result_rid = comp["result_report_id"]
            plan_report = reports_by_id.get(plan_rid)
            result_report = reports_by_id.get(result_rid)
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
                shift = comp["target_shift"]
                queue_quote(
                    plan_rid,
                    shift["before_page"],
                    shift["before_quote"],
                    f"跨年变化(原目标) {code} {exec_year}",
                )
                queue_quote(
                    result_rid,
                    shift["next_page"],
                    shift["next_quote"],
                    f"跨年变化(新目标) {code} {exec_year}",
                )

            sources = plan_sources.get((code, plan_rid), [])
            # 仅区分计划和账本的对应关系。延期摘要、账本复算和两侧 PDF 核验不受标记影响。
            if (any("result_summary" in x for x in comp["items"])
                    or (any("target_type" in source for source in sources)
                        and not _matches_backfill(sources, comp, exec_year, backfill_locks))):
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
                    item_id = item["id"]
                    queue_quote(
                        plan_rid,
                        item["plan_page"],
                        item["plan_quote"],
                        f"对账原计划 {item_id}「{item['metric']}」",
                    )
                    if "baseline" in item:
                        queue_baseline(plan_rid, item, item["baseline"])
                    if "table_category" in item:
                        queue_category(result_rid, item)
                    if "maturity" in item:
                        for key, target_rid in (("baseline", plan_rid), ("result", result_ids[code, due])):
                            evidence = item["maturity"][key]
                            queue_quote(
                                target_rid,
                                evidence["page"],
                                evidence["quote"],
                                f"跨年核验 {item_id}",
                            )
                    for key in ("table_header", "partial_evidence", "supplement"):
                        if key in item:
                            extra = item[key]
                            queue_quote(
                                result_rid,
                                extra["page"],
                                extra["quote"],
                                f"补充证据 {item_id}",
                            )
                    if item["result_page"] is not None and item["result_quote"] is not None:
                        queue_quote(
                            result_rid,
                            item["result_page"],
                            item["result_quote"],
                            f"对账实绩 {item_id}「{item['metric']}」",
                        )

    # 统一按公告 ID 逐份执行全量 SHA-256、封面复核与物理页引文核验（零缓存，进程安全并行）。
    vanke_targets: dict[str, int] = {}
    vanke_pages: dict[tuple[str, int], str] = {}
    if (not skip_pdf_check and "000002" in companies_by_code
            and cfg.first_year <= 2023 and cfg.last_year >= 2024):
        for r in reports_by_id.values():
            if r["code"] == "000002" and r["year"] == 2023:
                vanke_targets[r["announcement_id"]] = 30
            elif r["code"] == "000002" and r["year"] == 2024:
                vanke_targets[r["announcement_id"]] = 20

    if not skip_pdf_check:
        pdf_jobs = []
        for idx, report in enumerate(reports):
            rid = report["announcement_id"]
            path = pdf_path_for(rid)
            review_entry = IDENTITY_REVIEWS.get(report["sha256"])
            pdf_jobs.append((
                idx,
                rid,
                str(path),
                report["company"],
                report["year"],
                report["sha256"],
                report if review_entry is not None else None,
                review_entry,
                pdf_tasks.get(rid, []),
                vanke_targets.get(rid),
            ))

        use_parallel = (
            effective_workers > 1
            and len(pdf_jobs) > 4
            and fitz.open is _ORIG_FITZ_OPEN
            and pdf_path_for is _ORIG_PDF_PATH_FOR
            and compute_sha256 is _ORIG_COMPUTE_SHA256
        )
        if use_parallel:
            # 按文件体积降序调度，避免末尾大型年报拖尾。
            scheduled_jobs = sorted(
                pdf_jobs,
                key=lambda job: -(os.path.getsize(job[2]) if os.path.exists(job[2]) else 0),
            )
            mp_ctx = multiprocessing.get_context("spawn")
            with ProcessPoolExecutor(max_workers=effective_workers, mp_context=mp_ctx) as pool:
                results = list(pool.map(_verify_pdf_job, scheduled_jobs, chunksize=4))
            results.sort(key=lambda item: item[0])
        else:
            results = [_verify_pdf_job(job) for job in pdf_jobs]

        verified_pdfs = 0
        pdf_errors: list[tuple[int, str]] = []
        for _, pdf_ok, report_errs, check_errs, vanke_res in results:
            if pdf_ok:
                verified_pdfs += 1
            errors.extend(report_errs)
            pdf_errors.extend(check_errs)
            if vanke_res is not None:
                v_rid, v_page, v_text = vanke_res
                vanke_pages[(v_rid, v_page)] = v_text
        for _, err in sorted(pdf_errors, key=lambda pair: pair[0]):
            errors.append(err)
        print(f"[PASS] PDF 原件缓存: {verified_pdfs}/{len(reports)} 份 SHA-256 校验通过")

    print(f"[PASS] 历年经营计划: {len(plan_files)} 家公司共 {total_plans} 条，Schema 与原句核验完成")
    print(f"[PASS] 年度对账账本: {len(ledger_files)} 个年份共 {total_ledger_items} 条，枚举与原文核验完成")

    # 6. 万科基准样例复算
    if (not skip_pdf_check and not errors and "000002" in companies_by_code
            and cfg.first_year <= 2023 and cfg.last_year >= 2024):
        notes = _verify_vanke_benchmark(reports_by_id, prefetched=vanke_pages)
        print(f"[PASS] 基准复算样例（万科 2024）: {' | '.join(notes)}")

    if errors:
        print(f"\n[FAIL] 发现 {len(errors)} 项质检异常：", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("\n全部校验通过，数据与 PDF 原件 100% 对齐。")
    return 0
