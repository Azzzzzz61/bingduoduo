"""安全零误删缓存垃圾回收：仅清理未被引用的孤儿 PDF、配套 sidecar 与孤儿切片。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import (
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    MANIFEST_PATH,
    PDF_CACHE_DIR,
    ROOT,
    SECTIONS_CACHE_DIR,
    load_json,
)

IDENTITY_REVIEWS_PATH = ROOT / "config/pdf_identity_reviews.json"
_MIB = 1024 * 1024


def collect_keep_set(
    *,
    manifest_path: Path = MANIFEST_PATH,
    reviews_path: Path = IDENTITY_REVIEWS_PATH,
    plans_dir: Path = CURATED_PLANS_DIR,
    ledgers_dir: Path = CURATED_LEDGERS_DIR,
) -> tuple[set[str], set[str]]:
    """联合正式清单、封面复核表、历年计划与年度账本构造 100% 锁定引用集。"""
    manifest = load_json(manifest_path)
    manifest_ids = {
        str(row["announcement_id"])
        for row in manifest.get("reports", [])
        if row.get("announcement_id")
    }
    if not manifest_ids:
        raise ValueError("正式年报清单为空，拒绝执行缓存清理")

    if not reviews_path.is_file():
        raise ValueError(f"缺少封面复核表 {reviews_path}，拒绝执行缓存清理")
    reviews = load_json(reviews_path)
    review_ids = {
        str(rid)
        for entry in reviews.values()
        for rid in entry.get("announcement_ids", [])
        if rid
    }

    plan_ids: set[str] = set()
    if plans_dir.is_dir():
        for plan_file in sorted(plans_dir.glob("*.json")):
            data = load_json(plan_file)
            for entry in data.get("plans", []):
                if entry.get("report_id"):
                    plan_ids.add(str(entry["report_id"]))

    ledger_ids: set[str] = set()
    if ledgers_dir.is_dir():
        for ledger_file in sorted(ledgers_dir.glob("*.json")):
            data = load_json(ledger_file)
            for comp in data.get("companies", []):
                if comp.get("plan_report_id"):
                    ledger_ids.add(str(comp["plan_report_id"]))
                if comp.get("result_report_id"):
                    ledger_ids.add(str(comp["result_report_id"]))

    required_on_disk = manifest_ids | plan_ids | ledger_ids
    keep_ids = required_on_disk | review_ids
    return keep_ids, required_on_disk


def plan_cache_gc(
    *,
    manifest_path: Path = MANIFEST_PATH,
    reviews_path: Path = IDENTITY_REVIEWS_PATH,
    plans_dir: Path = CURATED_PLANS_DIR,
    ledgers_dir: Path = CURATED_LEDGERS_DIR,
    pdf_dir: Path = PDF_CACHE_DIR,
    sections_cache_dir: Path = SECTIONS_CACHE_DIR,
) -> dict[str, Any]:
    """扫描孤儿 PDF、配套 sidecar 与孤儿切片；若任何锁定 PDF 缺失则立即报错中止。"""
    keep_ids, required_on_disk = collect_keep_set(
        manifest_path=manifest_path,
        reviews_path=reviews_path,
        plans_dir=plans_dir,
        ledgers_dir=ledgers_dir,
    )
    missing_locked = [
        rid for rid in sorted(required_on_disk) if not (pdf_dir / f"{rid}.pdf").is_file()
    ]
    if missing_locked:
        sample = ", ".join(missing_locked[:5])
        raise ValueError(
            f"发现 {len(missing_locked)} 份锁定 PDF 在磁盘缺失（如 {sample}），立即中止清理，未删除任何文件"
        )

    orphan_pdfs = (
        sorted(
            p
            for p in pdf_dir.glob("*.pdf")
            if p.is_file() and not p.is_symlink() and p.stem not in keep_ids
        )
        if pdf_dir.is_dir()
        else []
    )
    orphan_sidecars = (
        sorted(
            p
            for p in pdf_dir.glob("*.json")
            if p.is_file() and not p.is_symlink() and p.stem not in keep_ids
        )
        if pdf_dir.is_dir()
        else []
    )
    orphan_sections = (
        sorted(
            p
            for p in sections_cache_dir.glob("*.json")
            if p.is_file() and not p.is_symlink() and p.stem not in keep_ids
        )
        if sections_cache_dir.is_dir()
        else []
    )

    by_company: dict[str, dict[str, Any]] = {}
    for pdf_path in orphan_pdfs:
        size = pdf_path.stat().st_size
        sidecar_path = pdf_path.with_suffix(".json")
        label = "未知公司"
        if sidecar_path.is_file():
            try:
                meta = load_json(sidecar_path)
                code = str(meta.get("code", "")).strip()
                company = str(meta.get("company", "")).strip()
                if code or company:
                    label = f"{code} {company}".strip()
            except (OSError, ValueError):
                pass
        bucket = by_company.setdefault(label, {"count": 0, "bytes": 0, "ids": []})
        bucket["count"] += 1
        bucket["bytes"] += size
        bucket["ids"].append(pdf_path.stem)

    pdf_bytes = sum(p.stat().st_size for p in orphan_pdfs)
    sidecar_bytes = sum(p.stat().st_size for p in orphan_sidecars)
    section_bytes = sum(p.stat().st_size for p in orphan_sections)
    total_bytes = pdf_bytes + sidecar_bytes + section_bytes
    return {
        "keep_ids": keep_ids,
        "required_on_disk": required_on_disk,
        "orphan_pdfs": orphan_pdfs,
        "orphan_sidecars": orphan_sidecars,
        "orphan_sections": orphan_sections,
        "pdf_bytes": pdf_bytes,
        "sidecar_bytes": sidecar_bytes,
        "section_bytes": section_bytes,
        "total_bytes": total_bytes,
        "by_company": by_company,
    }


def run_cache_gc(
    *,
    apply: bool = False,
    manifest_path: Path = MANIFEST_PATH,
    reviews_path: Path = IDENTITY_REVIEWS_PATH,
    plans_dir: Path = CURATED_PLANS_DIR,
    ledgers_dir: Path = CURATED_LEDGERS_DIR,
    pdf_dir: Path = PDF_CACHE_DIR,
    sections_cache_dir: Path = SECTIONS_CACHE_DIR,
) -> int:
    """执行缓存垃圾回收（默认 dry-run 仅打印清单；传 apply=True 安全删除孤儿文件）。"""
    plan = plan_cache_gc(
        manifest_path=manifest_path,
        reviews_path=reviews_path,
        plans_dir=plans_dir,
        ledgers_dir=ledgers_dir,
        pdf_dir=pdf_dir,
        sections_cache_dir=sections_cache_dir,
    )
    keep_ids: set[str] = plan["keep_ids"]
    required_on_disk: set[str] = plan["required_on_disk"]
    orphan_pdfs: list[Path] = plan["orphan_pdfs"]
    orphan_sidecars: list[Path] = plan["orphan_sidecars"]
    orphan_sections: list[Path] = plan["orphan_sections"]
    total_bytes: int = plan["total_bytes"]

    mode = "APPLY" if apply else "DRY-RUN"
    print(f"== 饼多多 缓存安全清理（{mode}）==")
    print(
        f"[CHECK] 锁定引用集 {len(keep_ids)} 个公告 ID"
        f"（磁盘已核验 {len(required_on_disk)}/{len(required_on_disk)} 份锁定 PDF 完好）"
    )
    print(
        f"[SCAN] 孤儿 PDF {len(orphan_pdfs)} 份（{plan['pdf_bytes'] / _MIB:.2f} MiB）、"
        f"配套 sidecar {len(orphan_sidecars)} 份（{plan['sidecar_bytes']} B）、"
        f"孤儿切片 {len(orphan_sections)} 份（{plan['section_bytes'] / _MIB:.2f} MiB），"
        f"合计可释放 {total_bytes / _MIB:.2f} MiB（{total_bytes} 字节）"
    )
    for label, info in sorted(plan["by_company"].items()):
        print(f"  - {label}: {info['count']} 份 PDF（{info['bytes'] / _MIB:.2f} MiB）")

    if not apply:
        print("[DRY-RUN] 演练模式未删除任何文件；确认后请使用 --apply 或 make cache-gc 执行清理。")
        return 0

    allowed_parents = {pdf_dir.resolve()}
    if sections_cache_dir.is_dir():
        allowed_parents.add(sections_cache_dir.resolve())

    deleted = 0
    for target in (*orphan_pdfs, *orphan_sidecars, *orphan_sections):
        if target.is_symlink() or target.parent.resolve() not in allowed_parents:
            raise ValueError(f"拒绝删除越界或符号链接路径：{target}")
        if target.stem in keep_ids:
            raise ValueError(f"拒绝删除锁定引用集内文件：{target}")
        target.unlink()
        deleted += 1

    still_missing = [
        rid for rid in sorted(required_on_disk) if not (pdf_dir / f"{rid}.pdf").is_file()
    ]
    if still_missing:
        raise RuntimeError(f"清理后锁定 PDF 完整性异常：缺失 {len(still_missing)} 份")

    print(
        f"[DONE] 已安全删除 {deleted} 个孤儿缓存文件，释放 {total_bytes / _MIB:.2f} MiB；"
        f"{len(required_on_disk)}/{len(required_on_disk)} 份锁定 PDF 100% 完好，"
        f"历史批跑与断点目录未触碰。"
    )
    return 0
