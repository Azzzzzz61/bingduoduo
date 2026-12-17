"""模型传输调度。工作线程只发送一次请求，主线程推进各批的重试与验收。"""

from __future__ import annotations

import random
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Callable, Generator

import requests

from .collect import _retry_after

Row = dict[str, Any]


@dataclass(frozen=True)
class Request:
    url: str
    key: str = field(repr=False)
    payload: Row = field(repr=False)
    tokens: int


@dataclass(frozen=True)
class Reply:
    content: str = field(default="", repr=False)
    usage: Row = field(default_factory=dict)
    finish: str = ""
    error: str = ""
    retry_after: float = 0
    fatal: bool = False
    elapsed_ms: int = 0


def post(request: Request) -> Reply:
    start = time.monotonic()

    def result(**kwargs: Any) -> Reply:
        return Reply(elapsed_ms=round((time.monotonic() - start) * 1000), **kwargs)

    try:
        resp = requests.post(request.url, json=request.payload,
                             headers={"Authorization": f"Bearer {request.key}"},
                             timeout=(10, 150), allow_redirects=False)
        status = resp.status_code
        if status >= 300:
            header = str(resp.headers.get("Retry-After", "")).strip()
            return result(error=f"HTTP_{status}", fatal=status < 500 and status not in (408, 429),
                          retry_after=_retry_after(header, time.time))
        data = resp.json()
        usage = data["usage"]
        counts = {k: int(usage[k]) for k in ("prompt_tokens", "completion_tokens",
                                             "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")
                  if k in usage}
        if min(counts["prompt_tokens"], counts["completion_tokens"], *counts.values()) < 0:
            raise ValueError
        choice = data["choices"][0]
        finish = choice.get("finish_reason")
        content = (choice["message"]["content"] or "").replace(request.key, "[已隐藏]")
        return result(content=content, usage=counts,
                      finish=finish if finish in ("stop", "length", "content_filter", "tool_calls") else "")
    except requests.Timeout:
        return result(error="TIMEOUT")
    except requests.RequestException:
        return result(error="NETWORK")
    except (KeyError, TypeError, IndexError, AttributeError, ValueError, OverflowError):
        return result(error="RESPONSE")


class RateGate:
    """令牌桶按请求上界扣减。重试也须重新取令牌，全局共享退避截止时间。"""

    def __init__(self, rpm: int, tpm: int, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, jitter: Callable[[], float] = random.random):
        if any(type(x) is not int or x < 1 for x in (rpm, tpm)):
            raise ValueError("RPM 和 TPM 必须为正整数")
        self.clock, self.sleep, self.jitter = clock, sleep, jitter
        self.rpm, self.tpm = rpm, tpm
        self.requests, self.tokens = float(rpm), float(tpm)
        self.last = self.until = clock()
        self.lock = Lock()

    def backoff(self, attempt: int, retry_after: float) -> None:
        with self.lock:
            delay = max(retry_after, 2**attempt) + self.jitter()
            self.until = max(self.until, self.clock() + delay)

    def acquire(self, tokens: int) -> None:
        if tokens > self.tpm:
            raise ValueError("单次请求上界超过 TPM，未发出请求")
        with self.lock:
            now = self.clock()
            elapsed = max(0.0, now - self.last)
            self.requests = min(self.rpm, self.requests + elapsed * self.rpm / 60)
            self.tokens = min(self.tpm, self.tokens + elapsed * self.tpm / 60)
            delay = max(0.0, self.until - now, (1 - self.requests) * 60 / self.rpm,
                        (tokens - self.tokens) * 60 / self.tpm)
            if delay:
                self.sleep(delay)
            self.last = max(now + delay, self.clock())
            self.requests = min(self.rpm, self.requests + (self.last - now) * self.rpm / 60) - 1
            self.tokens = min(self.tpm, self.tokens + (self.last - now) * self.tpm / 60) - tokens


Job = Generator[Request, Reply, Any]


class Scheduler:
    """至多保留并发上限份上下文。退出（含预算暂停）时收完已预留的批次。"""

    def __init__(self, workers: int, gate: RateGate):
        self.workers = workers
        self.gate = gate
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.pending: dict[Future[Reply], Job] = {}

    def _advance(self, job: Job, reply: Reply | None = None) -> None:
        try:
            request = next(job) if reply is None else job.send(reply)
        except StopIteration:
            return
        self.gate.acquire(request.tokens)
        self.pending[self.pool.submit(post, request)] = job

    def submit(self, job: Job) -> None:
        while len(self.pending) >= self.workers:
            self._receive()
        self._advance(job)

    def _receive(self) -> None:
        done, _ = wait(self.pending, return_when=FIRST_COMPLETED)
        for future in done:
            self._advance(self.pending.pop(future), future.result())

    def drain(self) -> None:
        error = None
        while self.pending:
            try:
                self._receive()
            except Exception as exc:
                error = error or exc
        if error:
            raise error

    def close(self) -> None:
        try:
            self.drain()
        finally:
            self.pool.shutdown()
