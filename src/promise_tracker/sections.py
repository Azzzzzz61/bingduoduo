"""Locate headings in the PDF body and export page-bound evidence fragments."""
import json
import re
import sys
from itertools import groupby

import fitz

from .common import CACHE, MANIFEST, ROOT, digest, pdf_path, save_json

INDEX = ROOT / "data/processed/sections.json"
VERSION = "3"
CN = "一二三四五六七八九十百"
LEVELS = [rf"^第[{CN}]+[章节]", rf"^[{CN}]+[、.．]", rf"^[（(][{CN}]+[）)]"]
PREFIX = re.compile("|".join(LEVELS))
PARENT = re.compile(r"(?:公司(?:关于公司)?)?未来发展(?:的)?(?:展望|讨论与分析)|发展战略和未来一年经营计划")
PLAN = re.compile(r"(?:公司)?(?:20\d\d年(?:度)?)?(?:公司)?(?:未来一年)?(?:经营计划|(?:重点)?工作计划)")
TABLE = re.compile(r"(?:境内|境外|海外)主要项目.{2,35}开发计划|(?:20\d\d年)?(?:公司)?(?:主要)?计划.{1,16}(?:项目|一览表)")
MAJOR = re.compile(rf"第[{CN}]+节(?:管理层讨论与分析|经营情况讨论与分析|董事会报告)")
NEXT_MAJOR = re.compile(rf"第[{CN}]+节(?:公司治理|重要事项|环境[与和]社会责任|监事会报告|财务报告)")
FLAGS = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES


def compact(s):
    return re.sub(r"\s+", "", s)


def page_lines(page):
    seen = 0
    for block in page.get_text("dict", flags=FLAGS)["blocks"]:
        for line in block.get("lines", []):
            raw = "".join(s["text"] for s in line["spans"]).strip()
            if not raw:
                continue
            box = [round(v, 2) for v in line["bbox"]]
            k = compact(raw)
            seen += 1
            if seen <= 5 and box[1] > page.rect.height * .89 and re.fullmatch(r"\d+(?:/\d+)?", k):
                continue
            if box[1] < page.rect.height * .12 and (re.fullmatch(r".{0,40}20\d\d年(?:度|年度)报告(?:全文)?", k)):
                continue
            yield (page.number+1, raw, box)


def management_lines(doc):
    # Some SSE files have bookmarks only for the audit attachment.
    bookmarks = [p for _, title, p in doc.get_toc() if MAJOR.fullmatch(compact(title)) and p > 0]
    active = False
    for idx in range(min(bookmarks)-1 if bookmarks else 0, len(doc)):
        rows = list(page_lines(doc[idx]))
        if any("目录" == compact(row[1]) for row in rows):
            continue
        previous = ""
        for row in rows:
            k = compact(row[1])
            if re.fullmatch(rf"第[{CN}]+节", previous):
                k = previous + k
            previous = compact(row[1])
            if MAJOR.fullmatch(k):
                active = True
            if active and NEXT_MAJOR.fullmatch(k):
                return
            if active:
                yield row


def heading(line):
    key = compact(line)
    body = PREFIX.sub("", key)
    if PARENT.fullmatch(body):
        return "outlook"
    if PLAN.fullmatch(body):
        return "plan"
    if TABLE.fullmatch(body):
        return "project_table"
    return None


def depth(key):
    for n, pattern in enumerate(LEVELS):
        if re.match(pattern, key):
            return n
    return 9


def ranges(lines):
    keys = [compact(r[1]) for r in lines]
    anchors = [(i, heading(r[1])) for i, r in enumerate(lines) if heading(r[1])]
    tracks = {}
    for i, kind in anchors:
        if kind == "project_table" and not tracks.get(i):
            # Standalone tables qualify only if introduced within a selected section.
            continue
        level = depth(keys[i])
        # An unnumbered project table belongs to the governing section.
        if kind == "project_table" and level == 9:
            level = 2
        if keys[i] == "发展战略和未来一年经营计划":
            level = 1
        end = len(lines)
        for j in range(i+1, len(lines)):
            k = keys[j]
            if re.fullmatch(r"[（(][一二三四五六]+[）)]20\d\d年到期的直接融资情况", k):
                end = j
                break
            if keys[i] == "发展战略和未来一年经营计划" and re.fullmatch(r"[一二]、(?:公司发展战略|未来一年经营计划)", k):
                continue
            if len(k) <= 55 and depth(k) <= level and not re.search(r"[。；;]", k):
                end = j
                break
        for j in range(i, end):
            tracks[j] = (i, kind)
    return tracks


def extract(row):
    path = pdf_path(row)
    if digest(path) != row["sha256"]:
        raise ValueError("文件哈希不匹配")
    folder = CACHE / "sections"
    cache = folder / (row["announcement_id"] + ".json")
    if cache.exists():
        old = json.loads(cache.read_text())
        if (old["version"], old["sha256"]) == (VERSION, row["sha256"]):
            return old
    with fitz.open(path) as doc:
        lines = list(management_lines(doc))
    covered = ranges(lines)
    chunks = []
    for (group, numbers) in groupby(sorted(covered), key=lambda i: (covered[i], lines[i][0])):
        (anchor, kind), page = group
        batch, count = [], 0
        for i in numbers:
            _, raw, bbox = lines[i]
            if count + len(raw) > 1500 and batch:
                chunks.append(dict(kind=kind, title=lines[anchor][1], source_page=page, lines=batch))
                batch, count = [], 0
            batch.append([raw, bbox])
            count += len(raw)
        if batch:
            chunks.append(dict(kind=kind, title=lines[anchor][1], source_page=page, lines=batch))
    pack = dict(version=VERSION, sha256=row["sha256"], chunks=chunks)
    save_json(cache, pack)
    return pack


def main():
    records = json.loads(MANIFEST.read_text())["reports"]
    index = []
    for r in records:
        item = dict(r)
        try:
            if "error" in r:
                raise ValueError(r["error"])
            chunks = extract(r)["chunks"]
            if not chunks:
                raise ValueError("未定位到可核对的正文章节")
            sections = []
            for (kind, title), group in groupby(chunks, key=lambda c: (c["kind"], c["title"])):
                pages = sorted({c["source_page"] for c in group})
                sections.append(dict(kind=kind, title=title, first=pages[0], last=pages[-1]))
            item["sections"] = sections
            item["chunks"] = len(chunks)
        except (RuntimeError, OSError, ValueError) as exc:
            item["error"] = str(exc)
        index.append(item)
        print(r["company"], r["year"], item.get("error", [(s["kind"],s["first"],s["last"]) for s in item.get("sections", [])]), flush=True)
    save_json(INDEX, index)
    return int(any("error" in r for r in index))


if __name__ == "__main__":
    sys.exit(main())
