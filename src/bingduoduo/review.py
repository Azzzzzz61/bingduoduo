"""将隔离队列按错误归类，仅摘录相关条目与本地原件的短片段。"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import fitz

from .config import load_json, normalize_text, pdf_path_for, save_text


def signature(error: str) -> tuple[str, list[str], str]:
    ids = sorted(set(re.findall(r"\d{6}-\d{4}-\d+|计划第\d+条", error)))
    if re.search(r"到期|跨期|is_expired|部分兑现|partial_evidence|已完成和未完成|口径|单位|扫描|乱码|"
                 r"不唯一|复算|改写已核验|分型冲突|比较方向|误用|跨年挂账", error):
        code = "MANUAL"
    elif "留空须单独" in error:
        code = "EMPTY_REASON"
    elif "未命中" in error or "输入切片" in error:
        code = "QUOTE"
    elif "越界" in error:
        code = "PAGE"
    elif "JSONDecodeError" in error:
        code = "JSON"
    elif "按序" in error or "顺序" in error:
        code = "ORDER"
    else:
        code = "SCHEMA"
    lines = [re.split(r"未命中，|（收到|: line \d+ column", line)[0] for line in error.splitlines()]
    return code, ids, "|".join(sorted(set(map(normalize_text, lines))))


def _excerpt(rid: str, page: Any, quote: str) -> str:
    if type(page) is not int or not rid.isdigit():
        return "缺少可定位物理页"
    try:
        with fitz.open(pdf_path_for(rid)) as doc:
            if not 1 <= page <= len(doc):
                return f"{rid} 物理第 {page} 页越界"
            text = normalize_text(doc[page - 1].get_text())
            anchor = normalize_text(quote)
            pos = next((text.find(anchor[i:i+6]) for i in range(0, len(anchor), 6)
                        if anchor[i:i+6] in text), 0)
            return f"{rid} 物理第 {page} 页 {text[max(0, pos-45):pos+115] or '无文字层'}"
    except (ValueError, RuntimeError, OSError):
        return f"{rid} 物理第 {page} 页无法读取"


def _brief(value: Any) -> str:
    return re.sub(r"[<>\x60\[\]]", " ", " ".join(str(value).split())[:180])


def write_review_pack(cache: Path, keys: set[str]) -> None:
    groups: dict[str, list[str]] = defaultdict(list)
    actions = {"SOURCE": "核对原件哈希、文字层和切片后重试", "MANUAL": "人工核对期间、单位和正反证据，保留原判待审",
               "TRANSPORT": "核对额度与接口后续跑断点", "QUOTE": "核对同页连续原句与切片",
               "PAGE": "按封面为第一页重定位", "ORDER": "对照计划编号补齐或重排"}
    for key in sorted(keys):
        queue = load_json(cache / "review_queue" / f"{key}.json")
        last = queue["attempts"][-1]
        code, raw = last["error_code"], last["raw"]
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        rows = data.get("items", data.get("plans"))
        for item_id in last["item_ids"] or ["整批"]:
            row = {}
            if isinstance(rows, list):
                row = next((x for i, x in enumerate(rows, 1) if isinstance(x, dict)
                            and item_id in (x.get("id"), f"计划第{i}条", "整批")), {})
            if "目标变化" in last["error"] and isinstance(data.get("target_shift"), dict):
                row = data["target_shift"]
            parts = []
            for prefix in ("source", "result", "plan", "before", "next"):
                if prefix + "_page" in row:
                    rid = queue["ids"][-1 if prefix in ("result", "next") else 0]
                    parts.append(_excerpt(rid, row[prefix + "_page"], str(row.get(prefix + "_quote", ""))))
            groups[code].append(
                f"- {key} / {item_id} · {_brief(last['error'])}\n"
                f"  - 模型摘录　{_brief(json.dumps(row, ensure_ascii=False) if row else raw) or '无回包'}\n"
                f"  - 原件摘录　{_brief('；'.join(parts)) or '未提供可定位原句'}\n"
                f"  - 建议　{actions.get(code, '复查字段约束和原始证据后重试')}"
            )
    save_text(cache / "review_pack.md", "# 本批隔离复核\n\n" + "\n\n".join(
        f"## {code}\n\n" + "\n".join(groups[code]) for code in sorted(groups)) + "\n")
