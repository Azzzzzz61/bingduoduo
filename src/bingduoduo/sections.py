"""定位年报 PDF 正文中的「未来发展展望 / 经营计划 / 项目计划表」章节并输出页级切片。"""

from __future__ import annotations

import json
import re
from itertools import groupby
from pathlib import Path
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
SECTION_CACHE_VERSION = "8.1"

_CN_NUM = "一二三四五六七八九十百"
_HEADING_LEVELS = [
    rf"^第[{_CN_NUM}]+[章节]",
    rf"^[{_CN_NUM}]+[、.．]",
    rf"^[（(][{_CN_NUM}]+[）)]",
    # 去空白后「3. 2022年经营计划」仍是标题，小数与括号内的负数则不是。
    r"^\d+(?:、|[.．](?=20\d\d年|[^\d]))",
    r"^[（(]\d+[）)](?=\D|20\d\d年)",
]
_HEADING_PREFIX_RE = re.compile("|".join(_HEADING_LEVELS))

_OUTLOOK_RE = re.compile(
    r"(?:公司)?(?:对|关于)?(?:公司)?(?:未来发展(?:的)?(?:展望|讨论与分析)|"
    r"(?:未来)?发展战略(?:和未来一年经营计划)?|未来展望|前景展望与应对措施)"
)
_PLAN_RE = re.compile(
    r"(?:公司)?(?:20\d\d年度?|下年度?|下一年度?|未来一年|明年)?(?:公司)?"
    r"(?:主要|重点)?(?:生产经营计划|经营计划|经营目标|工作计划|工作安排)|本公司发展战略及经营计划"
)
_PROJECT_TABLE_RE = re.compile(
    r"(?:境内|境外|海外)主要项目.{2,35}开发计划|(?:20\d\d年)?(?:公司)?(?:主要)?计划.{1,16}(?:项目|一览表)"
)
_CHAPTER = rf"第[{_CN_NUM}]+[章节]"
_DECIMAL_OUTLOOK = re.compile(r"(\d+)\.(\d+)展望")
_MAJOR_MDNA_RE = re.compile(
    r"\d+[.．、]讨论[与及]分析|"
    rf"(?:{_CHAPTER})?(?:(?:管理层|经营情况)讨论[与及]分析|董事会报告书?|董事长报告书|业务概览)"
)
_NEXT_MAJOR_RE = re.compile(
    rf"(?:{_CHAPTER}|\d+[.．、]?)?(?:内含价值(?:报告)?|公司治理(?:报告)?|重要事项|环境[与和]社会责任|"
    r"环境、社会与治理(?:[（(]ESG[）)])?|可持续发展报告|企业管治报告|监事会报告|财务报告|审计报告)"
    r"|公司治理、环境和社会"
)
_OUTLOOK_END = {"业务概览", "财务概览", "执行新保险合同准则", "资金需求、融资渠道和融资能力", "可能面对的风险"}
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
            # 部分年报的页脚标题在文字流中排在正文之前。
            if bbox[1] > page_height * 0.89 and re.fullmatch(r".{0,40}20\d\d年年?度报告（A股）", key):
                continue
            if bbox[1] < page_height * 0.12 and re.fullmatch(
                r".{0,40}20\d\d年(?:度|年度)报告(?:全文)?", key
            ):
                continue
            yield (page.number + 1, raw, bbox)


def iter_management_lines(doc: fitz.Document) -> Iterator[tuple[int, str, list[float]]]:
    """定位管理层讨论与分析（MD&A）主章节，遍历其间所有正文行。"""
    toc = [(normalize_text(title), n) for _, title, n in doc.get_toc() if n > 0]
    contents = {n for title, n in toc if title == "目录"}
    bookmarks = [(title, n) for title, n in toc if _MAJOR_MDNA_RE.fullmatch(title)]
    # 部分年报只在奇数页侧栏印主标题，书签直接指向经营分析首个子章节。
    if not bookmarks and any(title == "未来发展展望" for title, _ in toc):
        bookmarks = [(title, n) for title, n in toc if title in ("客户经营分析", "主要业务经营分析")]
    first_title, first_page = min(bookmarks, key=lambda item: item[1], default=("", 1))
    active = False
    numbered = False
    numeric_chapter = None

    for page_idx in range(first_page - 1, len(doc)):
        page = doc[page_idx]
        rows = list(iter_page_lines(page))
        # 横排常驻导航同时印有多个大章名，不能据其「财务报告」截断正文。
        nav = {normalize_text(row[1]) for row in rows if row[2][1] < page.rect.height * 0.06}
        if {"可持续发展报告", "财务报告"} <= nav:
            rows = [row for row in rows if row[2][1] >= page.rect.height * 0.06]
        keys = [normalize_text(row[1]) for row in rows]
        if page_idx + 1 in contents or "目录" in keys:
            continue
        # 无书签的导览页集中罗列章名、计划和风险标题，缺少连续正文。
        if (any(_MAJOR_MDNA_RE.fullmatch(k) for k in keys)
                and any(classify_heading(k) for k in keys)
                and ("可能面对的风险" in keys or any(_NEXT_MAJOR_RE.fullmatch(k) for k in keys))
                and not any(re.search("[。，；]", k) for k in keys if len(k) > 30)):
            continue
        # 备查文件和签署页也会单列「董事会报告」，无效书签同样不能开启正文。
        if not active and page_idx >= len(doc) * 0.9:
            return
        if page_idx + 1 == first_page and first_title and not first_title.startswith("第"):
            active = True
        # 无编号标题可能排在页顶，却在 PDF 文字流中最后出现。
        for key, row in zip(keys, rows):
            if row[2][1] >= page.rect.height * 0.12:
                continue
            if active and (not numbered or key.startswith("第")) and _NEXT_MAJOR_RE.fullmatch(key):
                return
            if not numbered and _MAJOR_MDNA_RE.fullmatch(key) and not key.startswith("第"):
                active = True
        previous_key = ""
        for current_key, row in zip(keys, rows):
            combined_key = (
                previous_key + current_key
                if re.fullmatch(_CHAPTER, previous_key)
                else current_key
            )
            previous_key = current_key
            if numeric_chapter and re.match(rf"^{numeric_chapter + 1}[.．、][\u4e00-\u9fff]", combined_key):
                return
            if _MAJOR_MDNA_RE.fullmatch(combined_key):
                number = re.match(r"^(\d+)[.．、]", combined_key)
                if number:
                    numeric_chapter = int(number[1])
                active = True
                numbered |= combined_key.startswith("第")
            if active and _NEXT_MAJOR_RE.fullmatch(combined_key):
                # 表内「内含价值」及段内「公司治理」也会独占一行，只认页顶或书签指向的独立章。
                standalone = combined_key not in {"内含价值", "公司治理"} or (combined_key, page_idx + 1) in toc
                if combined_key.startswith("第") or (not numbered and standalone):
                    return
            if active:
                yield row


def classify_heading(line: str) -> str | None:
    """判断正文行是否属于「未来展望」「经营计划」或「项目计划表」标题。"""
    if _DECIMAL_OUTLOOK.fullmatch(normalize_text(line)):
        return "outlook"
    body = _HEADING_PREFIX_RE.sub("", normalize_text(line)).rstrip("：:")
    body = re.sub(r"^\d+(?:\.\d+)+(?=前景展望)", "", body)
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
    # 有分级标题时沿用父章节的覆盖关系，无编号版式则按栏目标题、跨页页眉裁界。
    plain = not any(heading_depth(keys[idx]) in (1, 2) for idx, _ in anchors)
    management_pages = {row[0] for row, key in zip(lines, keys) if _MAJOR_MDNA_RE.fullmatch(key)}
    next_pages = {row[0] for row, key in zip(lines, keys) if key in _OUTLOOK_END and row[2][1] < 100}

    tracks: dict[int, tuple[int, str]] = {}
    for anchor_idx, kind in anchors:
        if kind == "project_table" and anchor_idx not in tracks:
            # 独立项目表只有在已被选中的展望/计划章节内出现才收录
            continue

        level = heading_depth(keys[anchor_idx])
        # 混排版式的无编号经营计划与「（三）经营计划」同级，内部可另列数字小节。
        # 避免将展望之外其他表格里孤立的「工作计划」扩展成整章。
        mixed_plan = kind == "plan" and level == 9 and not plain and (
            anchor_idx in tracks or "经营" in keys[anchor_idx]
        )
        if mixed_plan:
            level = 2
        plan_subsection = kind == "plan" and (mixed_plan or level in (3, 4))
        if kind == "project_table" and level == 9:
            level = 2
        if keys[anchor_idx] == "发展战略和未来一年经营计划":
            level = 1

        decimal = _DECIMAL_OUTLOOK.fullmatch(keys[anchor_idx])
        end_idx = len(lines)
        for cursor in range(anchor_idx + 1, len(lines)):
            key = keys[cursor]
            if decimal and re.match(rf"^{decimal[1]}\.{int(decimal[2]) + 1}[\u4e00-\u9fff]", key):
                end_idx = cursor
                break
            if plan_subsection and _MAJOR_MDNA_RE.fullmatch(key):
                continue  # 计划跨页，页眉重复管理层章节名
            if mixed_plan and (key in _OUTLOOK_END or key in {"风险和应对", "其他"}):
                end_idx = cursor
                break
            if plain and level == 9:
                page = lines[cursor][0]
                new_page = page != lines[cursor - 1][0]
                # 带小数编号的展望跨页时，章标题会重复；其后的插页没有该页眉。
                insert = re.match(r"\d+\.\d+前景展望", keys[anchor_idx]) and page not in management_pages
                if key in _OUTLOOK_END or (new_page and (page in next_pages or insert)):
                    end_idx = cursor
                    break
                if _MAJOR_MDNA_RE.fullmatch(key):
                    continue  # 跨页重复的章标题
                if heading_depth(key) >= 3:
                    continue  # 无编号正文不能在第一行短句处截断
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

        # 下一节首页的重复章名不能单独占用一页计划切片。
        if plan_subsection and _MAJOR_MDNA_RE.fullmatch(keys[end_idx - 1]):
            end_idx -= 1
            if re.fullmatch(r"20\d\d年度报告.*公司", keys[end_idx - 1]):
                end_idx -= 1
        for cursor in range(anchor_idx, end_idx):
            tracks[cursor] = (anchor_idx, kind)

    return tracks


def extract_sections(report_row: dict[str, Any]) -> dict[str, Any]:
    """提取单份年报的目标章节切片，优先命中版本和哈希一致的本地缓存。"""
    path = pdf_path_for(report_row["announcement_id"])
    if compute_sha256(path) != report_row["sha256"]:
        raise ValueError(f"PDF 哈希校验失败：{report_row['announcement_id']}")

    if report_row.get("text_issue"):
        return {"version": SECTION_CACHE_VERSION, "sha256": report_row["sha256"], "chunks": [],
                "reason": report_row["text_issue"]}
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

    if not lines:
        raise ValueError("未定位管理层讨论与分析，需人工核查")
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

    if not any(i != anchor for i, (anchor, _) in covered.items()):
        raise ValueError("未定位展望或计划正文，切片为空或仅含标题，需人工核查")
    payload = {"version": SECTION_CACHE_VERSION, "sha256": report_row["sha256"], "chunks": chunks}
    save_json(cache_path, payload)
    return payload


def run_sections(records: list[dict[str, Any]] | None = None, output: Path = SECTIONS_INDEX_PATH) -> int:
    """对 manifest 中所有年报执行章节定位并生成 data/processed/sections.json。"""
    if records is None:
        records = load_manifest()["reports"]
    index: list[dict[str, Any]] = []

    for row in records:
        item = dict(row)
        try:
            if "error" in row:
                raise ValueError(row["error"])
            payload = extract_sections(row)
            chunks = payload["chunks"]
            if not chunks:
                if not payload.get("reason"):
                    raise ValueError("未定位展望或计划正文，需人工核查")
                item["reason"] = payload["reason"]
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

    save_json(output, index)
    return int(any("error" in item for item in index))


def _pack_pages(pages: dict[int, str], budget: int) -> str:
    blocks = []
    for page, text in pages.items():
        block = f"=== PDF物理第 {page} 页 ===\n{text.strip()}\n"
        if budget < 80:
            break
        blocks.append(block[:budget])
        budget -= len(block)
    return "".join(blocks)


def build_plan_context(report_row: dict[str, Any], budget: int = 16000) -> str:
    """优先读计划，再补展望，避免过长行业分析挤掉经营目标。"""
    chunks = extract_sections(report_row)["chunks"]
    pages: dict[int, str] = {}
    for chunk in sorted(chunks, key=lambda c: c["kind"] != "plan"):
        page = chunk["source_page"]
        pages.setdefault(page, "")
    for chunk in chunks:
        pages[chunk["source_page"]] += "".join(line[0] + "\n" for line in chunk["lines"])
    return _pack_pages(pages, budget)


_CONSOLIDATED = r"合\s*并\s*(?:及\s*公\s*司\s*)?"
_INCOME = re.compile(_CONSOLIDATED + r"利\s*润\s*表(?=[ \t]*(?:\n|$|[（(]|20\d\d|单位))")
_FIN_END = re.compile(
    r"(?:母\s*公\s*司|本\s*公\s*司|公\s*司|个\s*别)\s*利\s*润\s*表|"
    rf"(?:{_CONSOLIDATED}|母\s*公\s*司\s*)?(?:现\s*金\s*流\s*量\s*表|"
    r"(?:股\s*东|所\s*有\s*者)\s*权\s*益\s*变\s*动\s*表)|财务报表附注\s*[\n（(]"
)
# 下一张报表的抬头可能另占数行，不能把仅含抬头的物理页计入利润表。
_FIN_HEADER = re.compile(
    rf"(?:{_CHAPTER}财务报告|财务报表|第\d+页|[一二三四五六七八九十零〇]+年年报|"
    r"[\u4e00-\u9fff（）()A-Za-z]+有限公司|[\u4e00-\u9fff]*20\d\d年年?度报告(?:全文|（A股）)?|"
    r"20\d\d年(?:12月31日(?:止年度)?|度)|[\d、./\-])+"
)
_INCOME_ROW = re.compile(r"营业总收入|营业收入|利息净收入|保险服务收入|已赚保费|手续费及佣金净收入")
_BUSINESS_HEADER = re.compile(r"(?:.*年度报告(?:全文)?)?[\d、.]*")
_BUSINESS = re.compile(r"主\s*营\s*业\s*务\s*(?:分行业|分产品|分地区|分销售模式|情况表|收入和成本)|"
                       r"营业收入构成|占公司营业收入或营业利润")
_BUSINESS_END = re.compile(r"产销量情况|成本分析表|主要客户|主要供应商|研发投入|费用情况|"
                           r"非主营业务|资产及负债状况|现金流量表|母公司利润表|合并利润表|"
                           r"(?:[（(]\d+[)）]|\d+、)(?!主营业务|营业收入|分行业|分产品|分地区)[^\d\s]{3,}")
_UNIT = re.compile(r"单位\s*[:：]\s*(?:人民币)?\s*(?:亿|万|千)?元")


def table_pages(doc: fitz.Document, numbers: range, *, income: bool) -> dict[int, str]:
    """按原文裁界，保留每页单位、列头、负号与括号，不做金额或行名替换。"""
    if income:
        start, end, header = _INCOME, _FIN_END, _FIN_HEADER
    else:
        start, end, header = _BUSINESS, _BUSINESS_END, _BUSINESS_HEADER
    pages: dict[int, str] = {}
    for n in numbers:
        text = doc[n - 1].get_text()
        if not pages:
            match = start.search(text)
            if not match or "目录" in normalize_text(text):
                continue
            if income and re.search(r"(?m)^\s*财务报表附注\s*[（(]", text[:match.start()]):
                continue
            unit = _UNIT.search(text, max(0, match.start() - 35), match.start())
            text = text[unit.start() if unit else match.start():]
        # 「合并及公司利润表（续）」包含「公司利润表」，不能据此截断。
        title = _INCOME.search(text) if income else None
        cut = end.search(text, title.end() if title else 0)
        part = text[:cut.start()] if cut else text
        header_only = cut and header.fullmatch(normalize_text(part))
        if part.strip() and not header_only:
            pages[n] = part
        if cut or len(pages) >= 8:
            if income and not _INCOME_ROW.search(normalize_text("".join(pages.values()))):
                pages.clear()
                continue
            break
    if income and not _INCOME_ROW.search(normalize_text("".join(pages.values()))):
        return {}
    return pages


def build_result_context(
    report_row: dict[str, Any], budget: int = 30000, *, include_income: bool = False
) -> str:
    """保留财务摘要、经营回顾和行业实绩重点页，剩余预算按正文顺序填充。"""
    path = pdf_path_for(report_row["announcement_id"])
    if compute_sha256(path) != report_row["sha256"]:
        raise ValueError("实绩 PDF 哈希不匹配")
    if report_row.get("text_issue"):
        return ""
    with fitz.open(path) as doc:
        management = list(dict.fromkeys(row[0] for row in iter_management_lines(doc)))
        if not management:
            raise ValueError(f"{report_row['announcement_id']} 未定位管理层讨论与分析")
        pages = {}
        # 摘要通常只列营业收入、归母净利润。合并利润表含总收入和净利润，
        # 也可能跨页，不能用后面的母公司利润表代替。
        if include_income:
            pages.update(table_pages(doc, range(management[-1] + 1, len(doc) + 1), income=True))
        for p in range(1, management[0] + 1):
            key = normalize_text(doc[p-1].get_text())
            if "目录" not in key and re.search("主要会计数据|主要财务指标|主要财务数据", key):
                for n in range(p, min(p+2, len(doc)+1)):
                    pages[n] = doc[n-1].get_text()
                break
        business = table_pages(doc, range(management[0], management[-1] + 1), income=False)
        texts = {n: doc[n-1].get_text() for n in management}
        priority = [n for n, t in texts.items() if re.search(
            "产销量|销售量|生产量|在建项目|项目进展|主营业务分析|经营情况讨论|经营情况回顾|实物销售量|完成年初",
            normalize_text(t))]
        for n in management[:4] + list(business) + priority[:10] + management:
            pages.setdefault(n, business.get(n, texts[n]))
    return _pack_pages(pages, budget)
