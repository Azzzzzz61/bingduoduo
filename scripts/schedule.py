"""生成用户级只读巡检任务描述（仅传递命令搜索路径，不复制密钥，不自动调用付费同步）。"""

from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_schedule(path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    log = str(root / "data/cache/verify.log")
    # 安全护栏：周日无人值守巡检仅运行零现金只读校验（make verify）。
    # 付费 API 同步通道（make sync / make sync-pilot）须经人工显式授权手动执行，严禁写入定时任务。
    payload = plistlib.dumps(
        {
            "Label": "com.bingduoduo.sync",
            "ProgramArguments": ["/usr/bin/make", "verify"],
            "WorkingDirectory": str(root),
            "EnvironmentVariables": {"PATH": os.environ["PATH"]},
            "StartCalendarInterval": {"Weekday": 0, "Hour": 9, "Minute": 0},
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False, mode="wb") as tmp:
            tmp.write(payload)
            tmp_path = tmp.name
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


if __name__ == "__main__":
    write_schedule(Path(sys.argv[1]))
