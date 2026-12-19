"""本地 Antigravity 代理批量抽取工作区（任务包导出、回包校验反馈与状态汇总）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .config import load_json, save_json

Row = dict[str, Any]
RECOMMENDED_MODELS = {
    "plan": "Gemini Helium (High)",
    "ledger": "Gemini Helium (XHigh)",
}
ESCALATION_MODEL = "Gemini Neon (XHigh)"


class AgentWorkspace:
    """管理本地代理抽取所需的 tasks / responses / errors / status.json。"""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.tasks_dir = self.root / "tasks"
        self.responses_dir = self.root / "responses"
        self.errors_dir = self.root / "errors"
        self.status_path = self.root / "status.json"
        for directory in (self.tasks_dir, self.responses_dir, self.errors_dir):
            directory.mkdir(parents=True, exist_ok=True)

    def task_path(self, key: str) -> Path:
        return self.tasks_dir / f"{key}.json"

    def response_path(self, key: str) -> Path:
        return self.responses_dir / f"{key}.json"

    def error_path(self, key: str) -> Path:
        return self.errors_dir / f"{key}.json"

    def clear_task(self, key: str) -> None:
        """批次通过验证并写入标准断点后，移除待办任务与旧错误文件。"""
        self.task_path(key).unlink(missing_ok=True)
        self.error_path(key).unlink(missing_ok=True)

    def export_task(
        self, *, key: str, kind: str, code: str, year: int, digest: str,
        ids: list[str], model: str, system: str, prompt: str,
    ) -> Path:
        """导出供本地 Antigravity 代理读取的完整切片任务包。"""
        path = self.task_path(key)
        payload: Row = {
            "key": key,
            "kind": kind,
            "code": code,
            "year": year,
            "digest": digest,
            "ids": ids,
            "model": model,
            "recommended_agent_model": RECOMMENDED_MODELS.get(kind, ESCALATION_MODEL),
            "escalation_agent_model": ESCALATION_MODEL,
            "system": system,
            "prompt": prompt,
        }
        save_json(path, payload)
        return path

    def load_response(self, key: str, expected_digest: str) -> tuple[Any, str | None] | None:
        """读取代理回包。不存在或信封 digest 过期时返回 None；JSON 损坏向上抛出。"""
        path = self.response_path(key)
        if not path.is_file():
            return None
        raw = load_json(path)
        if isinstance(raw, dict) and "response" in raw and ("digest" in raw or "agent_model" in raw):
            if raw.get("digest") and raw["digest"] != expected_digest:
                return None
            model = raw.get("agent_model")
            return raw["response"], (str(model) if model else None)
        return raw, None

    def response_sha(self, key: str) -> str:
        path = self.response_path(key)
        if not path.is_file():
            return ""
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def record_error(
        self, *, key: str, kind: str, code: str, year: int, digest: str, ids: list[str],
        error_code: str, error: str, failed_ids: list[str],
        targeted_prompt: str | None = None, targeted_ids: list[str] | None = None,
    ) -> Row:
        """记录精确机器核验失败原因，并在连续失败两次或需人工判定时标记升级 Neon。"""
        path = self.error_path(key)
        rsha = self.response_sha(key)
        attempt_count = 1
        if path.is_file():
            try:
                previous = load_json(path)
                if isinstance(previous, dict) and previous.get("digest") == digest:
                    prev_count = int(previous.get("attempt_count", 1))
                    attempt_count = prev_count if previous.get("response_sha") == rsha else prev_count + 1
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                attempt_count = 1
        escalate = attempt_count >= 2 or error_code == "MANUAL"
        record: Row = {
            "key": key,
            "kind": kind,
            "code": code,
            "year": year,
            "digest": digest,
            "response_sha": rsha,
            "ids": ids,
            "attempt_count": attempt_count,
            "escalate_to_neon": escalate,
            "next_agent_model": ESCALATION_MODEL if escalate else RECOMMENDED_MODELS.get(kind, ESCALATION_MODEL),
            "error_code": error_code,
            "error": error,
            "failed_ids": failed_ids,
        }
        if targeted_prompt is not None:
            record["targeted_prompt"] = targeted_prompt
            record["targeted_ids"] = list(targeted_ids or [])
        save_json(path, record)
        return record

    def write_status(
        self, *, pending: dict[str, str], errors: dict[str, Row],
        passed: int, skipped: int, directional_years: int, source_failures: int,
    ) -> Row:
        """写出工作区汇总看板，便于外层工作流决定并发扇出或升级模型。"""
        pending_plan = sorted(k for k, kind in pending.items() if kind == "plan")
        pending_ledger = sorted(k for k, kind in pending.items() if kind == "ledger")
        error_rows = [
            {
                "key": key,
                "kind": row["kind"],
                "attempt_count": row["attempt_count"],
                "escalate_to_neon": row["escalate_to_neon"],
                "next_agent_model": row["next_agent_model"],
                "error_code": row["error_code"],
                "failed_ids": row["failed_ids"],
                "error": row["error"],
            }
            for key, row in sorted(errors.items())
        ]
        ready = not pending and not errors and source_failures == 0
        status: Row = {
            "mode": "agent",
            "agent_dir": str(self.root),
            "ready_to_publish": ready,
            "pending_plan": pending_plan,
            "pending_ledger": pending_ledger,
            "errors": error_rows,
            "passed": passed,
            "skipped": skipped,
            "directional_years": directional_years,
            "source_failures": source_failures,
        }
        save_json(self.status_path, status)
        return status
