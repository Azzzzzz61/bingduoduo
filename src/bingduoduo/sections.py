"""定位年报 PDF 正文中的「未来发展展望 / 经营计划 / 项目计划表」章节并输出页级切片。"""

from __future__ import annotations

import json
import re
from itertools import groupby
from typing import Any, Iterator

import fitz

from .config import (
    SECTIONS_CACHE_DIR,
    SECTIONS_INDEX_PATH,
    compute_sha256,
    load_manifest,
    normalize_text,
    pdf_path_for,
    save_json,
)

# 章节切片格式版本（与本地缓存兼容）
SECTION_CACHE_VERSION = "3"

_CN_NUM = "一二三四五六七八九十百"
_HEADING_LEVELS = [
    rf"^第[{_CN_NUM}]+[章节]",
    rf"^[{_CN_NUM}]+[、.．]",
    rf"^[（(][{_CN_NUM}]+[）)]",
]
_HEADING_PREFIX_RE = re.compile("|".join(_HEADING_LEVELS))

_OUTLOOK_RE = re.compile(
    r"(?:公司(?:关于公司)?)?未来发展(?:的)?(?:展望|讨论与分析)|发展战略和未来一年经营计划"
)
_PLAN_RE = re.compile(
    r"(?:公司)?(?:20\d\d年(?:度)?)?(?:公司)?(?:未来一年)?(?:经营计划|(?:重点)?工作计划)"
)
_PROJECT_TABLE_RE = re.compile(
    r"(?:境内|境外|海外)主要项目.{2,35}开发计划|(?:20\d\d年)?(?:公司)?(?:主要)?计划.{1,16}(?:项目|一览表)"
)
_MAJOR_MDNA_RE = re.compile(
    rf"第[{_CN_NUM}]+节(?:管理层讨论与分析|经营情况讨论与分析|董事会报告)"
)
_NEXT_MAJOR_RE = re.compile(
    rf"第[{_CN_NUM}]+节(?:公司治理|重要事项|环境[与和]社会责任|监事会报告|财务报告)"
)
_TEXT_FLAGS = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES


def iter_page_lines(page: fitz.Page) -> Iterator[tuple[int, str, list[float]]]:
    """提取单页正文文字行与 PDF 坐标框，自动剔除页眉与页脚页码。"""
    seen = 0
    page_height = page.rect.height
    for block in page.get_text("dict", flags=_TEXT_FLAGS)["blocks"]:
        for line in block.get("lines", []):
            raw = "".join(span["text"] for span in line["spans"]).strip()
            if not raw:
                continue
            bbox = [round(v, 2) for v in line["bbox"]]
            key = normalize_text(raw)
            seen += 1
            # 过滤页脚纯页码
            if seen <= 5 and bbox[1] > page_height * 0.89 and re.fullmatch(r"\d+(?:/\d+)?", key):
                continue
            # 过滤页眉年报标题
            if bbox[1] < page_height * 0.12 and re.fullmatch(
                r".{0,40}20\d\d年(?:度|年度)报告(?:全文)?", key
            ):
                continue
            yield (page.number + 1, raw, bbox)


def iter_management_lines(doc: fitz.Document) -> Iterator[tuple[int, str, list[float]]]:
    """定位管理层讨论与分析（MD&A）主章节，遍历其间所有正文行。"""
    bookmarks = [
        page_num
        for _, title, page_num in doc.get_toc()
        if _MAJOR_MDNA_RE.fullmatch(normalize_text(title)) and page_num > 0
    ]
    start_idx = min(bookmarks) - 1 if bookmarks else 0
    active = False

    for page_idx in range(start_idx, len(doc)):
        rows = list(iter_page_lines(doc[page_idx]))
        if any(normalize_text(row[1]) == "目录" for row in rows):
            continue
        previous_key = ""
        for row in rows:
            current_key = normalize_text(row[1])
            combined_key = (
                previous_key + current_key
                if re.fullmatch(rf"第[{_CN_NUM}]+节", previous_key)
                else current_key
            )
            previous_key = current_key
            if _MAJOR_MDNA_RE.fullmatch(combined_key):
                active = True
            if active and _NEXT_MAJOR_RE.fullmatch(combined_key):
                return
            if active:
                yield row


def classify_heading(line: str) -> str | None:
    """判断正文行是否属于「未来展望」「经营计划」或「项目计划表」标题。"""
    body = _HEADING_PREFIX_RE.sub("", normalize_text(line))
    if _OUTLOOK_RE.fullmatch(body):
        return "outlook"
    if _PLAN_RE.fullmatch(body):
        return "plan"
    if _PROJECT_TABLE_RE.fullmatch(body):
        return "project_table"
    return None


def heading_depth(normalized_line: str) -> int:
    """返回标题层级（数值越小层级越高；无编号返回 9）。"""
    for level, pattern in enumerate(_HEADING_LEVELS):
        if re.match(pattern, normalized_line):
            return level
    return 9


def resolve_section_ranges(lines: list[tuple[int, str, list[float]]]) -> dict[int, tuple[int, str]]:
    """计算目标章节覆盖的行索引映射：{行号: (标题行号, 章节类别)}。"""
    keys = [normalize_text(row[1]) for row in lines]
    anchors = [(idx, classify_heading(row[1])) for idx, row in enumerate(lines)]
    anchors = [(idx, kind) for idx, kind in anchors if kind is not None]

    tracks: dict[int, tuple[int, str]] = {}
    for anchor_idx, kind in anchors:
        if kind == "project_table" and anchor_idx not in tracks:
            # 独立项目表只有在已被选中的展望/计划章节内出现才收录
            continue

        level = heading_depth(keys[anchor_idx])
        if kind == "project_table" and level == 9:
            level = 2
        if keys[anchor_idx] == "发展战略和未来一年经营计划":
            level = 1

        end_idx = len(lines)
        for cursor in range(anchor_idx + 1, len(lines)):
            key = keys[cursor]
            if re.fullmatch(r"[（(][一二三四五六]+[）)]20\d\d年到期的直接融资情况", key):
                end_idx = cursor
                break
            if keys[anchor_idx] == "发展战略和未来一年经营计划" and re.fullmatch(
                r"[一二]、(?:公司发展战略|未来一年经营计划)", key
            ):
                continue
            if len(key) <= 55 and heading_depth(key) <= level and not re.search(r"[。；;]", key):
                end_idx = cursor
                break

        for cursor in range(anchor_idx, end_idx):
            tracks[cursor] = (anchor_idx, kind)

    return tracks


def extract_sections(report_row: dict[str, Any]) -> dict[str, Any]:
    """提取单份年报的目标章节切片，优先命中版本和哈希一致的本地缓存。"""
    path = pdf_path_for(report_row["announcement_id"])
    if compute_sha256(path) != report_row["sha256"]:
        raise ValueError(f"PDF 哈希校验失败：{report_row['announcement_id']}")

    cache_path = SECTIONS_CACHE_DIR / f"{report_row['announcement_id']}.json"
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if (cached.get("version"), cached.get("sha256")) == (
            SECTION_CACHE_VERSION,
            report_row["sha256"],
        ):
            return cached

    with fitz.open(path) as doc:
        lines = list(iter_management_lines(doc))

    covered = resolve_section_ranges(lines)
    chunks: list[dict[str, Any]] = []
    for group_key, line_indices in groupby(
        sorted(covered),
        key=lambda i: (covered[i], lines[i][0]),
    ):
        (anchor_idx, kind), page_num = group_key
        batch: list[list[Any]] = []
        char_count = 0
        for line_idx in line_indices:
            _, raw_text, bbox = lines[line_idx]
            if char_count + len(raw_text) > 1500 and batch:
                chunks.append(
                    {
                        "kind": kind,
                        "title": lines[anchor_idx][1],
                        "source_page": page_num,
                        "lines": batch,
                    }
                )
                batch, char_count = [], 0
            batch.append([raw_text, bbox])
            char_count += len(raw_text)
        if batch:
            chunks.append(
                {
                    "kind": kind,
                    "title": lines[anchor_idx][1],
                    "source_page": page_num,
                    "lines": batch,
                }
            )

    payload = {"version": SECTION_CACHE_VERSION, "sha256": report_row["sha256"], "chunks": chunks}
    save_json(cache_path, payload)
    return payload


def run_sections() -> int:
    """对 manifest 中所有年报执行章节定位并生成 data/processed/sections.json。"""
    records = load_manifest()["reports"]
    index: list[dict[str, Any]] = []

    for row in records:
        item = dict(row)
        try:
            if "error" in row:
                raise ValueError(row["error"])
            chunks = extract_sections(row)["chunks"]
            if not chunks:
                raise ValueError("未定位到可核对的经营展望或计划章节")
            sections = []
            for (kind, title), group in groupby(chunks, key=lambda c: (c["kind"], c["title"])):
                pages = sorted({chunk["source_page"] for chunk in group})
                sections.append(
                    {"kind": kind, "title": title, "first": pages[0], "last": pages[-1]}
                )
            item["sections"] = sections
            item["chunks"] = len(chunks)
        except (RuntimeError, OSError, ValueError) as exc:
            item["error"] = str(exc)

        index.append(item)
        summary = item.get(
            "error",
            [(s["kind"], s["first"], s["last"]) for s in item.get("sections", [])],
        )
        print(f"  {row['company']} {row['year']}: {summary}", flush=True)

    save_json(SECTIONS_INDEX_PATH, index)
    return int(any("error" in item for item in index))
