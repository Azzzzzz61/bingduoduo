"""生成用户级任务描述，仅传递命令搜索路径，不复制密钥。"""

from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path


def write_schedule(path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    log = str(root / "data/cache/sync.log")
    path.write_bytes(
        plistlib.dumps(
            {
                "Label": "com.bingduoduo.sync",
                "ProgramArguments": ["/usr/bin/make", "sync"],
                "WorkingDirectory": str(root),
                "EnvironmentVariables": {"PATH": os.environ["PATH"]},
                "StartCalendarInterval": {"Weekday": 0, "Hour": 9, "Minute": 0},
                "StandardOutPath": log,
                "StandardErrorPath": log,
            }
        )
    )


if __name__ == "__main__":
    write_schedule(Path(sys.argv[1]))
