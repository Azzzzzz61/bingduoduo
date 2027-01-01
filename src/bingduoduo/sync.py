"""扫描公告、暂存核验、发布。预估模式只写忽略的本地缓存。"""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from typing import Any, Callable

import fitz

from .build import assemble_site_data, shards, write_shards
from .classifications import digest
from .offline import bundle
from .publish import commit_paths, recover
from .collect import (
    COLLECT_VERSION, IDENTITY_REVIEWS, SHANGHAI_TZ, IdentityError,
    cache_report, discover_reports, fetch_pdf, select_reports,
)
from .config import (
    CACHE_DIR,
    CONFIG_PATH,
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    MANIFEST_PATH,
    PILOT_PATH,
    ROOT,
    SECTIONS_CACHE_DIR,
    SECTIONS_INDEX_PATH,
    CompanyConfig,
    ProjectConfig,
    load_config,
    load_json,
    load_manifest,
    normalize_text,
    load_sections_index,
    save_json,
    WEB_DATA_PATH,
    compute_sha256,
    pdf_path_for,
)
from .extract import (
    BudgetExceeded,
    Engine,
    Row,
    extract_ledger_for_company_year,
    extract_plans_for_company,
)
from .schemas import validate_companies_config
from .sections import (
    SECTION_CACHE_VERSION, build_plan_context, classify_heading, extract_sections,
    iter_management_lines, published_quotes, run_sections, table_pages,
)
from .transport import Scheduler
from .verify import run_verify


def merge_companies(companies: tuple[CompanyConfig, ...], output: Path = CONFIG_PATH) -> None:
    raw = load_json(CONFIG_PATH)
    known = {c["code"]: c for c in raw["companies"]}
    for company in companies:
        row = {k: v for k, v in asdict(company).items() if v is not None}
        if company.code in known and known[company.code] != row:
            raise ValueError(f"{company.code} 已登记且信息不同，请核实")
        known[company.code] = row
    raw["companies"] = list(known.values())
    validate_companies_config(raw)
    save_json(output, raw)


def _checkpoint(code: str, year: int, stage: str, inputs: Row, work: Callable[[], Any],
                valid: Callable[[Any], bool] = lambda _: True) -> Any:
    """按阶段输入复用成功结果。失败记录只供诊断，不可当作空结果。"""
    sha = digest(inputs)
    path = CACHE_DIR / "stages" / code / str(year) / stage / f"{sha}.json"
    if path.exists():
        saved = load_json(path)
        if (saved.get("ok") and saved.get("input_sha") == sha
                and saved.get("output_sha") == digest(saved["output"]) and valid(saved["output"])):
            return saved["output"]
    try:
        output = work()
        if isinstance(output, dict) and "error" in output:
            if output.get("identity_rejected"):
                raise IdentityError(output["error"])
            raise ValueError(output["error"])
        save_json(path, dict(ok=True, input_sha=sha, output_sha=digest(output), output=output))
        return output
    except Exception as exc:
        save_json(path, dict(ok=False, input_sha=sha, error=str(exc)))
        raise


def _scan(cfg: ProjectConfig, selected: tuple[CompanyConfig, ...], stage: Path,
          failures: dict[tuple[str, int], str]) -> list[Row]:
    manifest = load_manifest()
    locked = {r["announcement_id"]: r for r in manifest["reports"]}
    if len(locked) != len(manifest["reports"]):
        raise ValueError("正式清单含重复公告 ID")
    today = datetime.now(SHANGHAI_TZ).date()
    scope = replace(cfg, disclosures_until=str(today), last_year=max(today.year - 1, cfg.last_year))
    for company in selected:
        if company.pre_listing(scope.last_year):
            continue
        try:
            # 巨潮一次查询返回多个年份，按查询截止年度及完整日期范围缓存。
            discovered = _checkpoint(
                company.code, scope.last_year, "catalog",
                dict(company=asdict(company), first=scope.first_year, until=str(today), version=COLLECT_VERSION),
                lambda: discover_reports(company, scope),
            )
            for row in discovered:
                if company.pre_listing(row["year"]):
                    continue
                old = locked.setdefault(row["announcement_id"], row)
                if (old["code"], old["year"]) != (company.code, row["year"]):
                    raise ValueError("同一公告 ID 对应不同公司或年份")
            print(f"{company.name} 查到 {len(discovered)} 份年报（含修订）", flush=True)
        except Exception as exc:
            for year in scope.years:
                if not company.pre_listing(year):
                    failures[company.code, year] = f"查询失败：{exc}"

    index = {r["announcement_id"]: r for r in load_sections_index()} if SECTIONS_INDEX_PATH.exists() else {}
    selected_codes = {company.code for company in selected}
    rows, sections, candidates = [], [], []
    ordered = sorted(locked.values(), key=lambda r: (
        "更新前" not in r.get("title", ""), r["disclosure_date"], r["announcement_id"]
    ), reverse=True)
    # 最多两个尚未消费的下载，主线程按稳定顺序核验、写缓存和断点。
    pending: dict[str, Future[bytes]] = {}
    downloads = iter(r for r in ordered if r.get("url") and re.fullmatch(r"[0-9]+", r["announcement_id"])
                     and not pdf_path_for(r["announcement_id"]).exists())
    with ThreadPoolExecutor(max_workers=2) as pool:
        for row in ordered:
            while len(pending) < 2:
                target = next(downloads, None)
                if target is None:
                    break
                pending[target["announcement_id"]] = pool.submit(fetch_pdf, target["url"])
            code, year, rid = row["code"], row["year"], row["announcement_id"]
            future = pending.pop(rid, None)
            try:
                path = pdf_path_for(rid)
                inputs = dict(report=row, version=COLLECT_VERSION, reviews=digest(IDENTITY_REVIEWS))
                candidates.append(_checkpoint(
                    code, year, "pdf", inputs,
                    lambda: cache_report(row, future) if future else cache_report(row),
                    lambda r: path.is_file() and compute_sha256(path) == r["sha256"],
                ))
            except IdentityError as exc:
                candidates.append(dict(row, error=str(exc), identity_rejected=True))
            except Exception as exc:
                failures[code, year] = f"公告 {rid} 缓存失败：{exc}"

    locked_ids = {r["announcement_id"] for r in manifest["reports"]}
    for report in select_reports(candidates, locked_ids):
        code, year, rid = report["code"], report["year"], report["announcement_id"]
        try:
            if "error" in report:
                raise ValueError(report["error"])

            def locate() -> Row:
                output = stage / "changes.json"
                if run_sections([report], output):
                    raise ValueError(load_json(output)[0]["error"])
                return load_json(output)[0]

            # 批次外保留正式索引原版本与页码区间，不触发无关公司重切；若旧索引缺 version 则从缓存补齐。
            previous = index.get(rid, {})
            if code not in selected_codes and previous.get("sha256") == report["sha256"] and "error" not in previous:
                if "version" not in previous:
                    cache_file = SECTIONS_CACHE_DIR / f"{rid}.json"
                    cached_ver = load_json(cache_file).get("version") if cache_file.is_file() else None
                    section = {**previous, "version": cached_ver}
                else:
                    section = previous
            else:
                section = _checkpoint(code, year, "sections",
                                      dict(report=report, version=SECTION_CACHE_VERSION,
                                           quotes=digest(published_quotes(report))), locate)
            rows.append(report)
            sections.append(section)
        except Exception as exc:
            failures[code, year] = f"公告 {rid} 缓存或切片失败：{exc}"

    save_json(stage / "sections.json", sections)
    raw = load_json(stage / "companies.json")
    covered = {(r["code"], r["year"]) for r in rows}
    while raw["last_year"] < scope.last_year and all(
        c.pre_listing(raw["last_year"] + 1) or (c.code, raw["last_year"] + 1) in covered
        for c in cfg.companies
    ):
        raw["last_year"] += 1
    if set(selected) == set(cfg.companies) and not failures:
        raw["last_year"] = scope.last_year
    if rows != manifest["reports"] or raw["last_year"] != cfg.last_year:
        raw["disclosures_until"] = manifest["as_of"] = str(today)
    save_json(stage / "companies.json", raw)
    save_json(stage / "reports.json", {**manifest, "reports": rows})
    return rows


def _coverage(stage: Path, engine: Engine, failures: dict[tuple[str, int], str],
              selected: tuple[CompanyConfig, ...]) -> None:
    """按执行年记录覆盖。首年仅提供计划基期，不能据此声称已对账。"""
    cfg = load_config(stage / "companies.json")
    manifest = load_json(stage / "reports.json")
    covered = {(r["code"], r["year"]) for r in manifest["reports"]}
    previous = {(r["code"], r["year"]): r for r in manifest.get("coverage", [])}
    queried = {c.code for c in selected}
    done = {(c["code"], int(p.stem)) for p in engine.ledgers.glob("*.json")
            for c in load_json(p)["companies"]}
    coverage = []
    for company in cfg.companies:
        code = company.code
        for year in cfg.years:
            pair = code, year
            old = previous.get(pair, {})
            if company.pre_listing(year):
                status, reason = "尚未上市", f"上市日期 {company.listed_date}"
            elif pair in failures:
                status, reason = "采集失败", failures[pair]
            elif pair not in covered:
                if code not in queried and old.get("status") != "未披露":
                    failures[pair] = "缺失年报且未完成公告查询"
                    status, reason = "采集失败", failures[pair]
                else:
                    status, reason = "未披露", old.get("reason") or "公告查询未发现该年度完整年报"
            elif pair in done:
                status, reason = "已对账", "已有年度账本"
            else:
                status = "无可核对计划"
                reason = engine.reasons.get((code, year, "ledger"))
                if not reason and (code, year - 1) not in covered:
                    reason = "无上一年度报告可供跨年对照"
                if not reason and old.get("status") == status:
                    reason = old["reason"]
                if not reason:
                    pending = getattr(engine, "agent_pending", ())
                    pending_agent = (
                        f"ledger-{code}-{year}" in pending
                        or f"plan-{code}-{year}" in pending
                    )
                    if engine.dry_run or pending_agent:
                        reason = "待本地代理抽取或核验" if pending_agent else "尚未执行抽取"
                    else:
                        reason = "缺少对账结果或规范留空原因"
                        status = "采集失败"
                        failures[pair] = reason
            record = dict(code=code, year=year, status=status, reason=reason)
            note = engine.reasons.get((code, year, "plan"))
            if code not in queried:
                note = old.get("plan_reason")
            if note:
                record["plan_reason"] = note
            coverage.append(record)
    save_json(CACHE_DIR / "coverage.json", coverage)
    save_json(stage / "reports.json", {**manifest, "coverage": coverage})


def _process(engine: Engine, company: CompanyConfig, rows: list[Row]) -> None:
    reports = [r for r in rows if r["code"] == company.code]
    # 同年优先可读的最新全文，同日优先明确标注的修订版本。
    latest = {}
    for r in sorted(reports, key=lambda r: (
        r["year"], not r.get("text_issue"), "更新前" not in r["title"], r.get("disclosure_date", ""),
        any(word in r["title"] for word in ("更新后", "修订", "更正", "更新版")), r["announcement_id"],
    )):
        latest[r["year"]] = r
    readable = []
    for year, report in latest.items():
        if report.get("text_issue"):
            engine.reasons[company.code, year, "plan"] = report["text_issue"]
            print(f"{company.name} {year} 公告 {report['announcement_id']}：{report['text_issue']}")
        else:
            readable.append(report)
    plans = extract_plans_for_company(engine, company, readable)

    def ledgers() -> None:
        # 人工选择的老版本计划继续绑定对应的老版 PDF。
        by_id = {r["announcement_id"]: r for r in reports}
        for plan in plans:
            latest[plan["report_year"]] = by_id[plan["report_id"]]
        for year, report in latest.items():
            if year - 1 not in latest:
                continue
            previous = latest[year - 1]
            blocked = next((r for r in (previous, report) if r.get("text_issue")), None)
            if blocked:
                engine.reasons[company.code, year, "ledger"] = f"{blocked['year']} {blocked['text_issue']}"
                continue
            # 实绩和新计划对照直接取当年原件，只依赖上年的结构化计划。
            if f"plan-{company.code}-{year-1}" in engine.reviews or f"plan-{company.code}-{year-1}" in engine.agent_pending:
                engine.reasons[company.code, year, "ledger"] = (
                    "上年计划待代理抽取或核验，暂停依赖对账"
                    if f"plan-{company.code}-{year-1}" in engine.agent_pending
                    else "上年计划隔离，暂停依赖对账"
                )
                continue
            extract_ledger_for_company_year(engine, previous, report, plans)

    if getattr(engine, "scheduler", None):
        engine.after_plans.append(ledgers)
    else:
        ledgers()


def _slice_warnings(chunks: list[Row], lines: list[tuple[int, str, list[float]]]) -> set[str]:
    """对照管理层原文与实际切片，识别合并总长无法发现的遗漏和污染。"""
    warnings: set[str] = set()
    pages: dict[int, list[str]] = {}
    plans = set()
    for chunk in chunks:
        if chunk["kind"] == "evidence":
            continue
        page = chunk["source_page"]
        if chunk["kind"] == "plan":
            plans.add(page)
        pages.setdefault(page, []).extend(normalize_text(t) for t, _ in chunk["lines"])
    if any(b - a >= 5 for a, b in zip(sorted(pages), sorted(pages)[1:])):
        warnings.add("切片页码跳变（相邻间隔至少5页）")
    if any(n not in plans and classify_heading(t) == "plan" for n, t, _ in lines):
        warnings.add("计划标题缺少计划切片")
    governance = re.compile(r"(?:第[一二三四五六七八九十]+[章节])?公司治理(?:、环境(?:表现)?和社会(?:责任)?|[及暨]企业管治报告)")
    if (any(governance.fullmatch(normalize_text(t)) for _, t, _ in lines)
            or any(governance.fullmatch(t) for texts in pages.values() for t in texts)):
        warnings.add("疑似越界至治理章")
    header = re.compile(r"(?:第.+[章节])?管理层讨论与分析|.*有限公司|.*年(?:年报|年度报告)|[-\d/]+")
    if any(all(header.fullmatch(t) for t in texts) for texts in pages.values()):
        warnings.add("疑似页眉截断")
    if pages and pages[max(pages)] and pages[max(pages)][-1].endswith(("、", "，", "：")):
        warnings.add("疑似末页断句")
    return warnings


def _health(rows: list[Row], selected: tuple[CompanyConfig, ...], engine: Engine,
            failures: dict[tuple[str, int], str]) -> None:
    scope = {c.code for c in selected}
    missing = [f"{r['code']}-{r['year']}" for r in load_json(CACHE_DIR / "coverage.json")
               if r["code"] in scope and r["status"] == "未披露"]
    short, scans, issues = [], [], []
    alerts: dict[str, list[str]] = {}
    for row in rows:
        if row["code"] not in scope:
            continue
        key = f"{row['code']}-{row['year']}/{row['announcement_id']}"
        if row.get("text_issue"):
            scans.append(key)
            issues.append(key)
            continue
        try:
            context = re.sub(r"=== PDF物理第 [0-9]+ 页 ===|\s+", "", build_plan_context(row))
            if len(context) < 60:
                short.append(key)
            with fitz.open(pdf_path_for(row["announcement_id"])) as doc:
                if not table_pages(doc, range(1, len(doc)+1), income=True):
                    scans.append(key)
                lines = list(iter_management_lines(doc))
                if lines:
                    for warning in _slice_warnings(extract_sections(row)["chunks"], lines):
                        alerts.setdefault(warning, []).append(key)
        except (RuntimeError, ValueError, OSError, KeyError) as exc:
            alerts.setdefault("体检异常", []).append(f"{key}（{exc}）")
    print(f"免费门禁体检　采集失败 {len(failures)}，纯方向零调用 {engine.directional_years} 年，"
          f"需调用硬目标 {engine.hard_batches} 批，计划待分型按全量估费 {engine.unknown_batches} 批")
    for label, values in (("未披露（疑似漏采）", missing), ("计划切片偏短（不足60字）", short),
                          ("无文字层或未识别合并利润表（请排查扫描件）", scans),
                          ("其中已登记文字层异常，跳过抽取", issues), *sorted(alerts.items())):
        print(f"{label} {len(values)}　{'、'.join(values)}")


def _source_snapshot() -> dict[str, str]:
    """同步可能跨越数小时，切换前再次检查期间是否有人工改动。"""
    paths = [CONFIG_PATH, MANIFEST_PATH, SECTIONS_INDEX_PATH,
             *CURATED_PLANS_DIR.glob("*.json"), *CURATED_LEDGERS_DIR.glob("*.json")]
    return {str(p): compute_sha256(p) for p in paths if p.exists()}


def _publish(stage: Path, engine: Engine) -> int:
    paths = dict(config=stage / "companies.json", manifest_path=stage / "reports.json",
                 index=stage / "sections.json", plans=engine.plans, ledgers=engine.ledgers)
    if run_verify(**paths):
        return 1

    web = stage / "web"
    web.mkdir()
    # 只复制构建所需源码，不复制密钥、缓存或正式数据。离线脚本从相邻 src 加载暂存分片。
    for name in ("index.html", "package.json", "tsconfig.json", "vite.config.ts", "build-offline.mjs"):
        shutil.copy2(ROOT / "web" / name, web / name)
    shutil.copytree(ROOT / "web/src", web / "src")
    shutil.copytree(ROOT / "src/bingduoduo", stage / "src/bingduoduo",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (web / "node_modules").symlink_to(ROOT / "web/node_modules", target_is_directory=True)
    output = web / "public/data"
    files = shards(assemble_site_data(**paths))
    write_shards(output, files)
    if bundle(output) != files:
        raise ValueError("暂存分片回读不一致")
    # 直接运行项目已安装的编译器，避免包管理器在暂存区尝试重装依赖。
    tools = web / "node_modules/.bin"
    for command in ([str(tools / "tsc"), "--noEmit"], [str(tools / "vite"), "build"],
                    ["node", "build-offline.mjs"]):
        subprocess.run(command, cwd=web, check=True,
                       env={**os.environ, "PYTHON": sys.executable})
    if not (web / "dist/index.html").is_file() or not (stage / "饼多多.html").stat().st_size:
        raise ValueError("缺少正式构建产物")
    for name, value in files.items():
        if load_json(web / "dist/data" / name) != value:
            raise ValueError(f"部署分片校验失败：{name}")

    pairs = [(paths["config"], CONFIG_PATH), (paths["manifest_path"], MANIFEST_PATH),
             (paths["index"], SECTIONS_INDEX_PATH), (engine.plans, CURATED_PLANS_DIR),
             (engine.ledgers, CURATED_LEDGERS_DIR), (output, WEB_DATA_PATH),
             (web / "dist", ROOT / "web/dist"), (stage / "饼多多.html", ROOT / "饼多多.html")]
    save_json(stage / "extract_state.json", engine.state)
    pairs.append((stage / "extract_state.json", CACHE_DIR / "extract_state.json"))
    snapshot = stage / "source.json"
    if snapshot.exists() and load_json(snapshot) != _source_snapshot():
        raise ValueError("同步期间正式数据有改动，已保留人工版本，请重新同步")
    commit_paths(pairs, CACHE_DIR / "publish.json")
    return 0


def run_sync(
    *, pilot: bool = False, dry_run: bool = False, limit: int | None = None, force: bool = False,
    max_cost_rmb: str | None = None, max_workers: int = 5, core_only_ledger: bool = True,
    codes: set[str] | None = None, agent_dir: Path | str | None = None, publish: bool = True,
) -> int:
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    if dry_run and agent_dir is not None:
        raise ValueError("--dry-run 与 --agent-dir 不能同时使用")
    resolved_agent_dir = Path(agent_dir) if agent_dir is not None else None
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with (CACHE_DIR / "sync.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("已有同步任务在运行") from None
        journal = CACHE_DIR / "publish.json"
        recover(journal)
        stage = Path(mkdtemp(dir=CACHE_DIR))
        try:
            save_json(stage / "source.json", _source_snapshot())
            cfg = load_config()
            candidates = load_config(PILOT_PATH).companies if pilot else cfg.companies
            if codes is not None:
                if not codes or codes - {company.code for company in candidates}:
                    raise ValueError("指定同步的公司不能为空且须在当前名单中")
                candidates = tuple(company for company in candidates if company.code in codes)
            if limit:
                candidates = tuple(sorted(
                    candidates, key=lambda c: (CURATED_PLANS_DIR / f"{c.code}.json").exists()
                ))
            selected = candidates[:limit]
            engine = Engine(dry_run=dry_run, force=force, cache=CACHE_DIR, defer_state=True,
                            max_workers=max_workers, core_only_ledger=core_only_ledger,
                            max_cost_rmb=max_cost_rmb, agent_dir=resolved_agent_dir,
                            plans=stage / "plans", ledgers=stage / "ledgers")
            merge_companies(selected, stage / "companies.json")
            shutil.copytree(CURATED_PLANS_DIR, engine.plans)
            shutil.copytree(CURATED_LEDGERS_DIR, engine.ledgers)
            failures: dict[tuple[str, int], str] = {}
            try:
                rows = _scan(load_config(stage / "companies.json"), selected, stage, failures)
                engine.scheduler = Scheduler(max_workers, engine.gate)
                try:
                    try:
                        for company in selected:
                            if any(code == company.code for code, _ in failures):
                                continue
                            _process(engine, company, rows)
                        engine.scheduler.drain()
                        for ledgers in engine.after_plans:
                            ledgers()
                    finally:
                        engine.scheduler.close()
                except BudgetExceeded as exc:
                    print(f"{exc}，已保存成功断点，未发布本批")
                    return 2
                for pair in engine.failed:
                    failures[pair] = "抽取隔离，详见 review_pack.md"
                _coverage(stage, engine, failures, selected)
            finally:
                engine.summary()
            if dry_run:
                _health(rows, selected, engine, failures)
                scope = {c.code for c in selected}
                pairs = {(r["code"], r["year"]) for r in rows if r["code"] in scope}
                print(f"预演已取得 {len(pairs)} 个公司年度原件，其中 {len(pairs - engine.years)} 个年度未进入估费")
            if engine.agent_workspace is not None:
                status = engine.agent_workspace.write_status(
                    pending=engine.agent_pending, errors=engine.agent_errors,
                    passed=engine.passed, skipped=engine.skipped,
                    directional_years=engine.directional_years, source_failures=len(failures),
                )
            save_json(CACHE_DIR / "sync_failures.json",
                      [dict(code=c, year=y, reason=r) for (c, y), r in failures.items()])
            if failures:
                print(f"{len(failures)} 个公司年度采集失败，未发布，详见 {CACHE_DIR / 'sync_failures.json'}")
                return 1
            if engine.agent_workspace is not None and not status["ready_to_publish"]:
                print(
                    f"待本地代理处理：计划 {len(status['pending_plan'])} 批、对账 {len(status['pending_ledger'])} 批"
                    f"（含核验待修 {len(status['errors'])} 批），详见 {engine.agent_workspace.status_path}"
                )
                return 3
            if dry_run or not publish:
                if not dry_run and not publish:
                    print("全部批次已通过机器核验并写入标准断点（已启用 --no-publish，未发布）")
                return 0
            return _publish(stage, engine)
        finally:
            # 回退若遇到持久性文件系统故障，保留日志和旧版本，供下次持锁恢复。
            if not journal.exists():
                shutil.rmtree(stage)
