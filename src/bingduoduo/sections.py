"""定位年报 PDF 正文中的「未来发展展望 / 经营计划 / 项目计划表」章节并输出页级切片。"""

from __future__ import annotations

import json
import re
from itertools import groupby
from pathlib import Path
from typing import Any, Iterator

import fitz

from .classifications import digest
from .config import (
    CURATED_LEDGERS_DIR,
    CURATED_PLANS_DIR,
    SECTIONS_CACHE_DIR,
    SECTIONS_INDEX_PATH,
    compute_sha256,
    load_json,
    load_manifest,
    normalize_text,
    pdf_path_for,
    save_json,
)

# 章节切片格式版本（与本地缓存兼容）
SECTION_CACHE_VERSION = "9.9"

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
    r"(?:公司)?(?:对|关于)?(?:公司)?(?:未来发展(?:的|和|与)?(?:展望|讨论与分析)|"
    r"(?:未来)?发展战略(?:和未来一年经营计划)?|未来展望|前景展望与应对措施|"
    r"(?:20\d\d|二[〇零][一二三四五六七八九][〇零一二三四五六七八九])年展望|"
    r"(?:环境|形势)与展望|战略(?:制定及)?执行情况|(?:20\d\d年)?业务展望(?:[及和]面对的经营风险)?)"
)
_PLAN_RE = re.compile(
    r"(?:公司)?(?:20\d\d年度?的?|新年度?|下年度?|下一年度?|未来一年|明年)?(?:公司)?"
    r"(?:主要|重点)?(?:生产经营计划|经营计划(?:与措施)?|经营目标|工作计划|工作安排)|"
    r"(?:本?公司发展战略及|市场环境与)经营计划"
)
_PROJECT_TABLE_RE = re.compile(
    r"(?:境内|境外|海外)主要项目.{2,35}开发计划|(?:20\d\d年)?(?:公司)?(?:主要)?计划.{1,16}(?:项目|一览表)"
)
_CHAPTER = rf"第[{_CN_NUM}]+[章节]"
_DECIMAL = re.compile(r"^(\d+(?:[.．](?!20\d\d年)\d{1,3})+)(?=20\d\d年|[^\d.．])")
_CHAIR = re.compile(rf"(?:{_CHAPTER})?董事长报告")
_ANNUAL_TARGET = re.compile(r"20\d\d年[，,]?(?:本)?(?:公司|集团)计划[^。；]{0,24}\d")
_MAJOR_MDNA_RE = re.compile(
    r"(?:\d+[.．、]?)?讨论[与及]分析|"
    rf"(?:{_CHAPTER}|[{_CN_NUM}]+、|[（(][{_CN_NUM}]+[）)]|\d+[.．、]?)?"
    r"(?:按[\u4e00-\u9fff]{2,12}编制的)?"
    r"(?:(?:管理层|经营层|经营情况)的?讨论[与及]分析|经营业绩回顾[与及](?:分析|展望))|"
    rf"(?:{_CHAPTER})?(?:董事[局会]报告书?(?:[及与和](?:管理层|经营层|经营情况)的?讨论[与及]分析)?|董事长报告书?|业务概览)"
)
_NEXT_MAJOR_RE = re.compile(
    rf"(?:{_CHAPTER}|[{_CN_NUM}]+、|\d+[.．、]?)?(?:内含价值(?:报告)?|"
    r"公司治理(?:报告|[及暨]企业管治报告|、环境(?:表现)?[与和]社会(?:责任)?)?|(?:其他)?重要事项|"
    r"环境[与和]社会责任|环境、社会[和与、](?:公司)?治理(?:信息|[（(]ESG[）)])?|"
    r"可持续发展(?:报告|信息|工作)|企业管治报告|监事会报告|财务报告|审计报告|股[份本]变动[及与和]股东情况)"
)
_ESG_SUBSECTION_RE = re.compile(r"^(?:\d+[.．、]?)?环境、社会[和与、](?:公司)?治理[（(]ESG[）)]$")
_OUTLOOK_END = {"业务概览", "财务概览", "财务报表分析", "执行新保险合同准则", "资金需求、融资渠道和融资能力",
                "风险和应对", "可能面对的风险", "面对的经营风险", "可能面对的主要风险及应对举措",
                "社会责任", "环境、社会、治理", "可持续发展工作"}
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


_CROSS_CHAPTER_REF = re.compile(
    rf"(?:详情)?(?:请)?(?:参见|详见|参阅)本报告(?:之)?[“\"「]?{_CHAPTER}"
)
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _is_section_mini_toc(rows: list[tuple[int, str, list[float]]], page_num: int) -> bool:
    """识别行首带 2–3 位页码且短行聚集的章节小目录扉页（如 '16  经营情况讨论与分析'）。"""
    if not rows or len(rows) > 25:
        return False
    keys = [normalize_text(row[1]).replace("\u200c", "") for row in rows]
    if any(re.search("[。，；]", k) for k in keys if len(k) > 30) or any(len(k) > 45 for k in keys):
        return False
    if any(re.search(r"[\d,]+(?:\.\d+)?\s*[%万元亿元]", raw) for _, raw, _ in rows):
        return False
    page_refs: list[int] = []
    for _, raw, _ in rows:
        match = re.match(r"^\s*(\d{2,3})\s+[\u4e00-\u9fff]", raw)
        if match:
            page_refs.append(int(match.group(1)))
    return (
        len(page_refs) >= 3
        and len(page_refs) * 2 >= len(rows)
        and page_refs == sorted(page_refs)
        and page_refs[0] >= 2
        and page_refs[-1] - page_refs[0] >= 5
        and any(b - a >= 2 for a, b in zip(page_refs, page_refs[1:]))
        and page_refs[-1] >= page_num
    )


def iter_management_lines(
    doc: fitz.Document, *, header_pages: set[int] | None = None, outlook_pages: set[int] | None = None,
    ignore_toc_start: bool = False,
) -> Iterator[tuple[int, str, list[float]]]:
    """定位管理层讨论与分析（MD&A）主章节，遍历其间所有正文行。"""
    toc = [(normalize_text(title), n) for _, title, n in doc.get_toc() if n > 0]
    contents = {n for title, n in toc if title == "目录"}
    toc_outlook = {n for title, n in toc if title == "展望"}
    if outlook_pages is not None:
        outlook_pages.update(toc_outlook)
    bookmarks = [] if ignore_toc_start else [(title, n) for title, n in toc if _MAJOR_MDNA_RE.fullmatch(title)]
    # 部分年报只在奇数页侧栏印主标题，书签直接指向经营分析首个子章节。
    if not bookmarks and any(title == "未来发展展望" for title, _ in toc):
        bookmarks = [(title, n) for title, n in toc if title in ("客户经营分析", "主要业务经营分析")]
    first_title, first_page = min(bookmarks, key=lambda item: item[1], default=("", 1))
    active = False
    numbered = False
    numeric_chapter = None

    seen_major: set[str] = set()
    toc_chapters: dict[str, int] = {}
    mdna_toc_page: int | None = None
    next_toc_page: int | None = None
    toc_offset: int | None = None
    toc_end_page: int | None = None
    for page_idx in range(first_page - 1, len(doc)):
        if active and toc_end_page is not None and page_idx + 1 >= toc_end_page:
            return
        page = doc[page_idx]
        rows = list(iter_page_lines(page))
        # 横排常驻导航同时印有多个大章名，不能据其「财务报告」或「公司治理」截断正文。
        nav = {normalize_text(row[1]) for row in rows if row[2][1] < page.rect.height * 0.06}
        if ({"财务报告", "审计报告及财务报告", "财务报告及其他"} & nav) and (
            {"可持续发展报告", "公司治理", "公司治理、环境与社会", "公司治理、环境和社会"} & nav
        ):
            rows = [row for row in rows if row[2][1] >= page.rect.height * 0.06]
        # 目录指向独立「展望」页时，若页顶栏目标题在 PDF 文字流中落到页尾，需归位到页首。
        if page_idx + 1 in toc_outlook and any(
            normalize_text(row[1]) == "展望" and row[2][1] < page.rect.height * 0.16 for row in rows
        ):
            top_rows = [row for row in rows if row[2][1] < page.rect.height * 0.16]
            body_rows = [row for row in rows if row[2][1] >= page.rect.height * 0.16]
            rows = top_rows + body_rows
        keys = [normalize_text(row[1]).replace("\u200c", "") for row in rows]
        no_prose = not any(re.search("[。，；]", k) for k in keys if len(k) > 30)
        dotted_toc = sum(1 for k in keys if re.search(r"[.…·]{4,}\d{1,4}$|[.…·]{6,}", k)) >= 3
        chapter_count = sum(1 for k in keys if re.match(rf"^{_CHAPTER}", k))
        has_mdna_and_next = (
            any(_MAJOR_MDNA_RE.fullmatch(k) for k in keys)
            and any(_NEXT_MAJOR_RE.fullmatch(k) for k in keys)
        )
        is_toc = (
            page_idx + 1 in contents
            or "目录" in keys
            or "目录CONTENTS" in keys
            or ("CONTENTS" in keys and "目录" in "".join(keys))
            or ("经营层讨论与分析" in keys and "公司业务概要" in keys and not any(len(k) > 30 for k in keys))
            or (not active and no_prose and (
                dotted_toc or (has_mdna_and_next and ("页次" in keys or chapter_count >= 3))
            ))
        )
        # 书签直指无编号管理层章首（可能是章节导览扉页）时先激活章节，避免被小目录跳过。
        if (page_idx + 1 == first_page and first_title and not first_title.startswith("第")
                and page_idx + 1 not in contents and "目录" not in keys):
            active = True
        if is_toc:
            if not bookmarks and not active:
                for k in keys:
                    m = re.fullmatch(rf"({_CHAPTER}[^\d.…·]{{2,20}}?)[.…·]{{3,}}(\d{{1,4}})", k)
                    if m:
                        title_text, pno = m.group(1), int(m.group(2))
                        toc_chapters[title_text] = pno
                        if _MAJOR_MDNA_RE.fullmatch(title_text) and mdna_toc_page is None:
                            mdna_toc_page = pno
                        elif mdna_toc_page is not None and next_toc_page is None and pno > mdna_toc_page and _NEXT_MAJOR_RE.fullmatch(title_text):
                            next_toc_page = pno
                if mdna_toc_page is not None and toc_offset is None:
                    # 若整本年报所有章节均采用纯图片扉页，校验目录标注页码在对应偏移处均为零正文扉页。
                    raw_nums = [int(s) for s in page.get_text().splitlines()[:3] if s.strip().isdigit()]
                    candidates = [page_idx + 1 - n for n in raw_nums if abs((page_idx + 1) - n) <= 10]
                    if 0 not in candidates:
                        candidates.append(0)
                    for cand in candidates:
                        check_pages = [p for p in toc_chapters.values() if 1 <= p + cand <= len(doc)]
                        if (len(check_pages) >= 3
                                and 1 <= mdna_toc_page + cand <= len(doc)
                                and sum(1 for p in check_pages if not any(iter_page_lines(doc[p + cand - 1]))) >= 3
                                and not any(iter_page_lines(doc[mdna_toc_page + cand - 1]))):
                            toc_offset = cand
                            break
            continue
        # 无书签的导览页集中罗列章名、计划和风险标题，缺少连续正文；章首小目录同理跳过。
        if (any(_MAJOR_MDNA_RE.fullmatch(k) for k in keys)
                and any(classify_heading(k) for k in keys)
                and ("可能面对的风险" in keys or "财务报表分析" in keys or any(_NEXT_MAJOR_RE.fullmatch(k) for k in keys))
                and no_prose):
            continue
        if active and no_prose and dotted_toc and any(_MAJOR_MDNA_RE.fullmatch(k) for k in keys):
            continue
        if _is_section_mini_toc(rows, page_idx + 1):
            continue
        # 备查文件和签署页也会单列「董事会报告」，无效书签同样不能开启正文。
        if not active and page_idx >= len(doc) * 0.9:
            return
        # 先合并独占行的章号及跨行章标题再判断整页，避免把下一章的章号或页脚送入实绩上下文。
        for i in range(1, len(keys)):
            if re.fullmatch(_CHAPTER, keys[i - 1]):
                keys[i] = keys[i - 1] + keys[i]
            elif keys[i - 1] in ("管理层讨论", "管理层") and keys[i] in ("与分析", "讨论与分析"):
                keys[i] = keys[i - 1] + keys[i]
            elif re.fullmatch(rf"{_CHAPTER}管理层(?:讨论)?", keys[i - 1]) and keys[i] in ("与分析", "讨论与分析"):
                keys[i] = keys[i - 1] + keys[i]
        # 无书签且章扉页为纯图片时，依据文字目录与前置章节物理页校准激活管理层正文。
        if not active and mdna_toc_page is not None:
            for k in keys:
                if k in toc_chapters and toc_chapters[k] < mdna_toc_page:
                    toc_offset = (page_idx + 1) - toc_chapters[k]
            if toc_offset is not None and page_idx + 1 == mdna_toc_page + toc_offset and len(keys) <= 2:
                active = True
                numbered = True
                if next_toc_page is not None and not any(
                    iter_page_lines(doc[next_toc_page + toc_offset - 1])
                ) if 1 <= next_toc_page + toc_offset <= len(doc) else False:
                    toc_end_page = next_toc_page + toc_offset
        mdna_header = any(
            k in seen_major and r[2][1] < page.rect.height * 0.12 for k, r in zip(keys, rows)
        )

        def is_inline_esg(idx: int, k: str, r: tuple[int, str, list[float]]) -> bool:
            """识别管理层章内嵌 ESG 子章节（如太保 7 / 环境、社会和治理（ESG）），避免误判为下一大章。"""
            if k.startswith("第") or (k, page_idx + 1) in toc:
                return False
            if not _ESG_SUBSECTION_RE.fullmatch(k) or r[2][1] < page.rect.height * 0.12:
                return False
            return mdna_header or (idx > 0 and bool(re.fullmatch(r"\d{1,2}", keys[idx - 1])))

        if active:
            for i, (key, row) in enumerate(zip(keys, rows)):
                if not _NEXT_MAJOR_RE.fullmatch(key) or is_inline_esg(i, key, row):
                    continue
                # 「其他」勾选项和不适用声明不应单独把治理首页带入结果上下文。
                if key.startswith("第") and all(
                    re.fullmatch(r"[-\d/]+|[（(]五[）)]其他|[□√☑适用不]+|七、公司因不适用准则.*", k)
                    or re.fullmatch(_CHAPTER, k) for k in keys[:i]
                ):
                    return
                # 章名之前如还有同页正文，只截掉章名及其后内容。
                if (key.startswith("第") or not numbered) and (
                    (key, page_idx + 1) in toc or key not in {"内含价值", "公司治理"}
                    or len(rows) <= 5 or "CORPORATEGOVERNANCE" in keys
                ) and not any(len(k) > 24 or classify_heading(k) for k in keys[:i]):
                    if i and row[2][1] > page.rect.height * 0.25 and len(rows) > 5 and key != "内含价值":
                        continue
                    return
        # 遇到重复章名时连同同页的页码和发行人栏一起去除。
        if any(k in seen_major and k.startswith("第") and r[2][1] < page.rect.height * 0.12
               for k, r in zip(keys, rows)):
            keep = [(k, r) for k, r in zip(keys, rows)
                    if not (r[2][1] < page.rect.height * 0.07
                            and re.fullmatch(r".*有限公司|[二〇零一三四五六七八九]{4}年年报|\d+", k))]
            keys, rows = [k for k, _ in keep], [r for _, r in keep]
        if not active and page_idx >= len(doc) / 2 and "董事会报告" in keys and not numbered:
            continue  # 财务附注中的独立行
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
        for i, (combined_key, row) in enumerate(zip(keys, rows)):
            if (active and re.fullmatch(_CHAPTER, combined_key) and i + 1 < len(keys)
                    and _NEXT_MAJOR_RE.fullmatch(keys[i + 1])):
                return
            if (numeric_chapter and row[2][1] < page.rect.height * 0.15
                    and re.match(rf"^{numeric_chapter + 1}[.．、][\u4e00-\u9fff]", combined_key)):
                return
            if _MAJOR_MDNA_RE.fullmatch(combined_key):
                if combined_key in seen_major and row[2][1] < page.rect.height * 0.12:
                    if header_pages is not None:
                        header_pages.add(row[0])
                    continue
                seen_major.add(combined_key)
                number = re.match(r"^(\d+)[.．、]?讨论", combined_key)
                if number:
                    numeric_chapter = int(number[1])
                active = True
                numbered |= combined_key.startswith("第")
            if active and _NEXT_MAJOR_RE.fullmatch(combined_key) and not is_inline_esg(i, combined_key, row):
                # 表内「内含价值」及段内「公司治理」也会独占一行，只认页顶或书签指向的独立章。
                standalone = combined_key not in {"内含价值", "公司治理"} or (combined_key, page_idx + 1) in toc
                if combined_key.startswith("第") or (not numbered and standalone):
                    return
            if active:
                yield row


def _heading_body(line: str) -> str:
    """保留年份，先分离带空格的编号，再处理中文序号或多级编号。"""
    key = normalize_text(line).rstrip("：:")
    decimal = _DECIMAL.match(key)
    if decimal:
        return key[decimal.end():]
    return _HEADING_PREFIX_RE.sub("", re.sub(r"^\d{1,2}(?=[\u4e00-\u9fff])", "", key))


def classify_heading(line: str) -> str | None:
    """判断正文行是否属于「未来展望」「经营计划」或「项目计划表」标题。"""
    key = normalize_text(line)
    body = _heading_body(line)
    if _OUTLOOK_RE.fullmatch(body) or (
        body == "展望" and (_DECIMAL.match(key) or heading_depth(key) == 1)
    ):
        return "outlook"
    if _PLAN_RE.fullmatch(body) and key.rstrip("：:") != "工作计划":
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


def resolve_section_ranges(
    lines: list[tuple[int, str, list[float]]], *, header_pages: set[int] | None = None,
    outlook_pages: set[int] | None = None,
) -> dict[int, tuple[int, str]]:
    """计算目标章节覆盖的行索引映射：{行号: (标题行号, 章节类别)}。"""
    keys = [normalize_text(row[1]) for row in lines]
    anchors = [
        (
            idx,
            classify_heading(row[1]) or (
                "outlook"
                if outlook_pages and row[0] in outlook_pages and keys[idx] == "展望" and row[2][1] < 160
                else None
            ),
        )
        for idx, row in enumerate(lines)
    ]
    anchors = [(idx, kind) for idx, kind in anchors if kind is not None]
    # 无书签且无标准编号展望标题时，兜底识别页首独立栏目标题「展望」（须紧随同页正文）。
    if not anchors:
        anchors = [
            (idx, "outlook")
            for idx, row in enumerate(lines)
            if keys[idx] == "展望" and row[2][1] < 100
            and idx + 1 < len(lines) and lines[idx + 1][0] == row[0] and len(keys[idx + 1]) >= 20
        ]
    # 有分级标题时沿用父章节的覆盖关系，无编号版式则按栏目标题、跨页页眉裁界。
    plain = not any(heading_depth(keys[idx]) in (1, 2) for idx, _ in anchors)
    management_pages = {row[0] for row, key in zip(lines, keys) if _MAJOR_MDNA_RE.fullmatch(key)}
    management_pages.update(header_pages or ())
    next_pages = {row[0] for row, key in zip(lines, keys) if key in _OUTLOOK_END and row[2][1] < 100}

    tracks: dict[int, tuple[int, str]] = {}
    # 董事长报告中的年度指标常在跨行正文中，不把后续业务回顾或财务分析当成计划。
    for start, key in enumerate(keys):
        if _CHAIR.fullmatch(key):
            end = next((i for i in range(start + 1, len(keys))
                        if keys[i] in {"业务回顾", "董事长"} or _MAJOR_MDNA_RE.fullmatch(keys[i])
                        or heading_depth(keys[i]) == 0), len(keys))
            if _ANNUAL_TARGET.search("".join(keys[start:end])):
                tracks.update({i: (start, "plan") for i in range(start, end)})
    bodies = [_heading_body(key) if len(key) <= 45 else key for key in keys]
    min_toc_outlook = min(outlook_pages) if outlook_pages else None
    formal_outlook = min(
        (lines[i][0] for i, k in anchors if k == "outlook" and heading_depth(keys[i]) in (1, 2)),
        default=None,
    )
    level1_outlook = min(
        (lines[i][0] for i, k in anchors if k == "outlook" and heading_depth(keys[i]) == 1),
        default=None,
    )
    level1_by_idx: dict[int, str] = {}
    current_l1 = ""
    for i, key in enumerate(keys):
        if heading_depth(key) == 1 and len(key) <= 55:
            current_l1 = key
        level1_by_idx[i] = current_l1
    pending_refs: list[tuple[int, int, str]] = []
    substantive_anchor = False
    for anchor_idx, kind in anchors:
        if kind == "project_table" and anchor_idx not in tracks:
            # 独立项目表只有在已被选中的展望/计划章节内出现才收录
            continue
        # 目录已明确指向「展望」页时，忽略远早于该页的业务回顾流程图/卡片中孤立无编号「经营计划」。
        if (kind == "plan" and min_toc_outlook is not None and heading_depth(keys[anchor_idx]) == 9
                and keys[anchor_idx] == "经营计划" and lines[anchor_idx][0] + 5 < min_toc_outlook):
            continue
        # 已有带章节编号的公司级展望主章节时，忽略早于主章节的业务条线内低层级/无编号「20xx年展望」子标题。
        if (kind == "outlook" and formal_outlook is not None and heading_depth(keys[anchor_idx]) >= 3
                and re.fullmatch(r"(?:20\d\d|二[〇零][一二三四五六七八九]{2})年展望", bodies[anchor_idx])
                and lines[anchor_idx][0] < formal_outlook):
            continue
        # 已有一级编号公司级展望主章时，忽略早于主章的行业情况二级「（四）未来展望」或业务分部四级「（6）未来发展展望」。
        if (kind == "outlook" and level1_outlook is not None and lines[anchor_idx][0] < level1_outlook
                and ((heading_depth(keys[anchor_idx]) == 2 and bodies[anchor_idx] == "未来展望"
                      and "所处行业情况" in level1_by_idx.get(anchor_idx, ""))
                     or (heading_depth(keys[anchor_idx]) == 4
                         and bodies[anchor_idx] in ("未来展望", "未来发展展望")))):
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

        # 外层 (三) 下另起全角（一）至（四），不能把产品技术等子项误当成同级标题。
        nested_plan = (kind == "plan" and keys[anchor_idx].startswith("(")
                       and any(k.startswith("（一）") for k in keys[anchor_idx + 1:anchor_idx + 5]))
        cn_order = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        nested_cn = 0
        decimal = _DECIMAL.match(keys[anchor_idx])
        if decimal:
            prefix, _, suffix = decimal[1].replace("．", ".").rpartition(".")
            sibling = f"{prefix}.{int(suffix) + 1}"
        end_idx = len(lines)
        for cursor in range(anchor_idx + 1, len(lines)):
            key = keys[cursor]
            if (bodies[cursor] in _OUTLOOK_END or bodies[cursor].startswith("可能面对的风险（")
                    or re.fullmatch(r"可能面[对临]的风险(?:及对策|和应对措施)?", bodies[cursor])
                    or re.fullmatch("二[〇零][一二三四五六七八九][〇零一二三四五六七八九]年概览", key)):
                # 展望主标题下首行即进入低层级风险子节（后接对应措施）时，不提前截断为空。
                if (kind == "outlook" and heading_depth(key) > level
                        and all(re.fullmatch(r"[□√☑适用不]+", k) for k in keys[anchor_idx + 1 : cursor])):
                    continue
                end_idx = cursor
                break
            if decimal and re.match(rf"^{re.escape(sibling)}(?=20\d\d年|[\u4e00-\u9fff])", key):
                end_idx = cursor
                break
            if nested_plan and key.startswith("（") and heading_depth(key) == 2:
                continue
            if re.fullmatch(_CHAPTER, key) or (key.startswith("第") and _MAJOR_MDNA_RE.fullmatch(key)
                                              and not plan_subsection):
                end_idx = cursor
                break
            if _MAJOR_MDNA_RE.fullmatch(key) and (plan_subsection or lines[cursor][2][1] < 100):
                continue  # 计划跨页，页眉重复管理层章节名
            if kind == "plan" and key == "其他":
                end_idx = cursor
                break
            if plain and level == 9:
                page = lines[cursor][0]
                new_page = page != lines[cursor - 1][0]
                # 带小数编号的展望跨页时，章标题会重复；其后的插页没有该页眉。
                insert = (header_pages is not None and page not in management_pages
                          and re.match(r"\d+\.\d+前景展望", keys[anchor_idx]))
                if new_page and (page in next_pages or insert):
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
            # 「（三）经营计划」内部从「一、」起顺次编号的重点工作子项，不能误当成外层一级标题截断。
            if kind == "plan" and level == 2 and anchor_idx in tracks and heading_depth(key) == 1:
                cn_match = re.match(r"^([一二三四五六七八九十]+)[、.．]", key)
                if (cn_match and cn_order.get(cn_match.group(1)) == nested_cn + 1
                        and not re.search(r"不适用准则|接待调研|公司治理|重大事项|质量回报|市值管理", key)):
                    nested_cn += 1
                    continue
            if len(key) <= 55 and heading_depth(key) <= level and not re.search(r"[。；;]", key):
                end_idx = cursor
                break

        # 下一节首页的重复章名不能单独占用一页计划切片。
        if plan_subsection and _MAJOR_MDNA_RE.fullmatch(keys[end_idx - 1]):
            end_idx -= 1
            if re.fullmatch(r"20\d\d年度报告.*公司", keys[end_idx - 1]):
                end_idx -= 1
        # 新页仅包含页眉页脚，首个正文标题已进入下一节。
        while end_idx > anchor_idx + 1 and lines[end_idx - 1][0] != lines[anchor_idx][0]:
            page = lines[end_idx - 1][0]
            start = end_idx - 1
            while start and lines[start - 1][0] == page:
                start -= 1
            page_keys = keys[start:end_idx]
            if all(re.fullmatch(r"[-\d/]+", k) for k in page_keys):
                end_idx = start
                continue
            if any(75 < r[2][1] < 740 or len(r[1]) > 35 for r in lines[start:end_idx]):
                break
            if not all(re.fullmatch(r".*有限公司|经营业绩|[-\d/]+|.*(?:年度报告|年年报)", k)
                       for k in page_keys):
                break
            end_idx = start
        # A+H 双规则年报在「按内地规则编制」章内仅写跨章索引（如“参见第四章 董事会报告”）时，
        # 优先保留实质展望正文，避免与第四章正文混切导致页码跳变或偏短。
        body_keys = keys[anchor_idx + 1 : end_idx]
        body_text = "".join(body_keys)
        if body_keys and len(body_keys) <= 4 and len(body_text) <= 120 and _CROSS_CHAPTER_REF.search(body_text):
            pending_refs.append((anchor_idx, end_idx, kind))
            continue
        substantive_anchor = True
        for cursor in range(anchor_idx, end_idx):
            tracks[cursor] = (anchor_idx, kind)

    if not substantive_anchor:
        for anchor_idx, end_idx, kind in pending_refs:
            for cursor in range(anchor_idx, end_idx):
                tracks[cursor] = (anchor_idx, kind)

    return tracks


def published_quotes(report: dict[str, Any]) -> list[tuple[int, str]]:
    """只读该公告已经入库的计划引文，作为切片断点的附加输入。"""
    code = report.get("code", "")
    if not re.fullmatch(r"[0-9]{6}", code):
        return []
    source = CURATED_PLANS_DIR / f"{code}.json"
    if not source.exists():
        return []
    rid = report["announcement_id"]
    quotes = [(p["source_page"], normalize_text(p["source_quote"])) for p in load_json(source)["plans"]
              if p["report_id"] == rid]
    # 跨年追问引用的次年目标可能没有单独列入计划清单。
    year = report.get("year")
    if isinstance(year, int):
        ledger = CURATED_LEDGERS_DIR / f"{year}.json"
        if ledger.exists():
            for company in load_json(ledger)["companies"]:
                if company["code"] != code or company["result_report_id"] != rid:
                    continue
                shift = company.get("target_shift") or {}
                if shift.get("next_quote"):
                    page, text = shift["next_page"], normalize_text(shift["next_quote"])
                    if not any(n == page and text in q for n, q in quotes):
                        quotes.append((page, text))
    return quotes


def _retain_evidence(path: Path, chunks: list[dict[str, Any]], quotes: list[tuple[int, str]]) -> None:
    """独立留存风险应对等已引用的原文行，不把整个风险小节重新并入展望。"""
    pages: dict[int, str] = {}
    for chunk in chunks:
        n = chunk["source_page"]
        pages[n] = pages.get(n, "") + normalize_text("".join(t for t, _ in chunk["lines"]))
    missing = sorted((n, q) for n, q in quotes if q not in pages.get(n, ""))
    if not missing:
        return
    with fitz.open(path) as doc:
        for n, group in groupby(missing, key=lambda item: item[0]):
            rows = list(iter_page_lines(doc[n - 1]))
            text = "".join(normalize_text(t) for _, t, _ in rows)
            original = normalize_text(doc[n - 1].get_text())
            selected: set[int] = set()
            for _, quote in group:
                if not quote or quote not in original or quote not in text:
                    raise ValueError(f"第 {n} 页已发布计划原句未命中")
                start = text.index(quote)
                offset = 0
                for i, (_, raw, _) in enumerate(rows):
                    end = offset + len(normalize_text(raw))
                    if end > start and offset < start + len(quote):
                        selected.add(i)
                    offset = end
            for _, indices in groupby(enumerate(sorted(selected)), key=lambda pair: pair[1] - pair[0]):
                lines = [[rows[i][1], rows[i][2]] for _, i in indices]
                chunks.append(dict(kind="evidence", title="已核验计划引文", source_page=n, lines=lines))
    chunks.sort(key=lambda chunk: chunk["source_page"])


def extract_sections(report_row: dict[str, Any]) -> dict[str, Any]:
    """提取单份年报的目标章节切片，优先命中版本和哈希一致的本地缓存。"""
    path = pdf_path_for(report_row["announcement_id"])
    if compute_sha256(path) != report_row["sha256"]:
        raise ValueError(f"PDF 哈希校验失败：{report_row['announcement_id']}")

    if report_row.get("text_issue"):
        return {"version": SECTION_CACHE_VERSION, "sha256": report_row["sha256"], "chunks": [],
                "reason": report_row["text_issue"]}
    quotes = published_quotes(report_row)
    cache_path = SECTIONS_CACHE_DIR / f"{report_row['announcement_id']}.json"
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if (cached.get("version"), cached.get("sha256"), cached.get("quotes_sha")) == (
            SECTION_CACHE_VERSION,
            report_row["sha256"], digest(quotes),
        ):
            return cached

    header_pages: set[int] = set()
    outlook_pages: set[int] = set()
    with fitz.open(path) as doc:
        lines = list(iter_management_lines(doc, header_pages=header_pages, outlook_pages=outlook_pages))
        if not lines:
            raise ValueError("未定位管理层讨论与分析，需人工核查")
        covered = resolve_section_ranges(lines, header_pages=header_pages, outlook_pages=outlook_pages)
        # 若书签直接跳过前置董事会报告导致只切到跨章指引句，则从首页回退重扫以定位前置实质展望。
        body_text = "".join(
            normalize_text(lines[i][1]) for i, (anchor, _) in covered.items() if i != anchor
        )
        if body_text and len(body_text) <= 120 and _CROSS_CHAPTER_REF.search(body_text):
            fb_header: set[int] = set()
            fb_outlook: set[int] = set()
            fb_lines = list(
                iter_management_lines(
                    doc, header_pages=fb_header, outlook_pages=fb_outlook, ignore_toc_start=True
                )
            )
            if fb_lines:
                fb_covered = resolve_section_ranges(
                    fb_lines, header_pages=fb_header, outlook_pages=fb_outlook
                )
                fb_body = "".join(
                    normalize_text(fb_lines[i][1]) for i, (anchor, _) in fb_covered.items() if i != anchor
                )
                if len(fb_body) > len(body_text):
                    lines, covered = fb_lines, fb_covered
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
    _retain_evidence(path, chunks, quotes)
    payload = {"version": SECTION_CACHE_VERSION, "sha256": report_row["sha256"],
               "quotes_sha": digest(quotes), "chunks": chunks}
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
            item["version"] = payload.get("version", SECTION_CACHE_VERSION)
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


_CONSOLIDATED = r"合\s*[并幵]\s*(?:及\s*(?:(?:母\s*)?公\s*司|银\s*行)\s*)?"
_INCOME = re.compile(
    _CONSOLIDATED + r"利\s*润\s*表(?:[ \t]*和\s*(?:母\s*公\s*司\s*)?利\s*润\s*表)?"
    r"(?=[ \t\x00-\x08\x0b\x0c\x0e-\x1f]*(?:\n|$|[（(]|[-－]\s*续|20\d\d年|单位))"
)
_FIN_END = re.compile(
    r"(?:母\s*公\s*司|本\s*公\s*司|公\s*司|个\s*别)\s*利\s*润\s*表|"
    rf"(?:{_CONSOLIDATED}|母\s*公\s*司\s*)?(?:现\s*金\s*流\s*量\s*表|"
    r"(?:股\s*东|所\s*有\s*者)\s*权\s*益\s*变\s*动\s*表)|财务报表附注\s*[\n（(]"
)
# 下一张报表的抬头可能另占数行，不能把仅含抬头的物理页计入利润表。
_FIN_HEADER = re.compile(
    rf"(?:{_CHAPTER}财务报告|财务报表|第\d+页|[一二三四五六七八九十零〇]+年年?报|"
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
        raw_text = doc[n - 1].get_text()
        clean_text = _CTRL_RE.sub(" ", raw_text)
        if not pages:
            match = start.search(clean_text)
            if not match or "目录" in normalize_text(clean_text):
                continue
            if income and re.search(r"(?m)^\s*财务报表附注\s*[（(]", clean_text[:match.start()]):
                continue
            unit = _UNIT.search(clean_text, max(0, match.start() - 35), match.start())
            offset = unit.start() if unit else match.start()
            raw_text = raw_text[offset:]
            clean_text = clean_text[offset:]
        # 「合并及公司利润表（续）」或同页重复标题含「公司利润表」，不能据此截断。
        if income:
            spans = [m.span() for m in _INCOME.finditer(clean_text)]
            title = _INCOME.search(clean_text)
            cut = next(
                (m for m in end.finditer(clean_text, title.end() if title else 0)
                 if not any(s <= m.start() < e for s, e in spans)),
                None,
            )
        else:
            title = None
            cut = end.search(clean_text)
        part = raw_text[:cut.start()] if cut else raw_text
        clean_part = clean_text[:cut.start()] if cut else clean_text
        header_only = cut and header.fullmatch(normalize_text(clean_part))
        # 双语年报下一张表的页眉常只含中英文品牌与页码，或目录侧栏。
        if income and cut and not title and re.fullmatch(
            r"(?:[\u4e00-\u9fff]{2,12}[A-Za-z]{3,40}\d{1,4}|[\u4e00-\u9fff\d]*ANNUALREPORT[\u4e00-\u9fff\d]*)",
            normalize_text(clean_part),
        ):
            header_only = True
        if clean_part.strip() and not header_only:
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
        rows = list(iter_management_lines(doc))
        management = list(dict.fromkeys(row[0] for row in rows))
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
        # 同一物理页可由管理层正文转入治理章，不能重新读入被裁掉的后半页。
        last = management[-1]
        if any(_NEXT_MAJOR_RE.fullmatch(normalize_text(t)) for t in texts[last].splitlines()):
            texts[last] = "\n".join(t for n, t, _ in rows if n == last)
            business.pop(last, None)
        priority = [n for n, t in texts.items() if re.search(
            "产销量|销售量|生产量|在建项目|项目进展|主营业务分析|经营情况讨论|经营情况回顾|实物销售量|完成年初",
            normalize_text(t))]
        for n in management[:4] + list(business) + priority[:10] + management:
            pages.setdefault(n, business.get(n, texts[n]))
    return _pack_pages(pages, budget)
