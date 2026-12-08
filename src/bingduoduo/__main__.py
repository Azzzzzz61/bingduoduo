"""允许使用 python3 -m bingduoduo 运行命令行。"""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
