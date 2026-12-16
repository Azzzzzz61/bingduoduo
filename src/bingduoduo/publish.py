"""同一文件系统逐路径原子交换，事务日志保留旧版本供失败或进程中断后回退。"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from .config import load_json, save_json


def _exchange(source: Path, target: Path) -> None:
    """交换非空目录或文件，读者不会遇到被移空的目录。"""
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(source), os.fsencode(target)
    if sys.platform == "darwin":
        result = libc.renamex_np(src, dst, 2)  # RENAME_SWAP
    elif sys.platform.startswith("linux"):
        result = libc.renameat2(-100, src, -100, dst, 2)  # AT_FDCWD, RENAME_EXCHANGE
    else:
        raise RuntimeError("当前系统不支持原子目录交换")
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))


def recover(journal: Path) -> None:
    if not journal.exists():
        return
    for entry in reversed(load_json(journal)):
        source, target = Path(entry["source"]), Path(entry["target"])
        # 即使进程在交换后、写下一条日志前中断，也可凭文件标识判定是否完成。
        if target.exists() and target.stat().st_ino == entry["inode"]:
            if entry["exists"]:
                _exchange(source, target)
            else:
                os.replace(target, source)
    journal.unlink()


def commit_paths(pairs: list[tuple[Path, Path]], journal: Path) -> None:
    if journal.exists():
        raise RuntimeError("有待回退的发布，禁止覆盖事务日志")
    changes = [
        dict(source=str(src), target=str(dest), exists=dest.exists(), inode=src.stat().st_ino)
        for src, dest in pairs
    ]
    save_json(journal, changes)
    try:
        for entry in changes:
            src, dest = Path(entry["source"]), Path(entry["target"])
            if entry["exists"]:
                _exchange(src, dest)
            else:
                os.replace(src, dest)
        journal.unlink()
    except BaseException:
        recover(journal)
        raise
