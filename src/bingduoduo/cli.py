"""饼多多统一命令行入口（python3 -m bingduoduo <子命令>）。"""

from __future__ import annotations

import argparse
import sys

from .build import run_build
from .collect import run_collect
from .sections import run_sections
from .verify import run_verify


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bingduoduo",
        description="饼多多 —— A 股年报经营计划跨年追踪数据管道",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    collect_cmd = sub.add_parser("collect", help="从巨潮抓取或按锁定清单复现年报 PDF")
    mode = collect_cmd.add_mutually_exclusive_group()
    mode.add_argument("--locked", action="store_true", help="按 data/manifest/reports.json 锁定清单校验/补下 PDF")
    mode.add_argument("--refresh", action="store_true", help="重新查询巨潮公开公告目录")

    sub.add_parser("sections", help="定位年报 PDF 中的未来发展展望与经营计划章节")

    verify_cmd = sub.add_parser("verify", help="运行全量 QA 质检（Schema、枚举、PDF 原句与复算样例）")
    verify_cmd.add_argument(
        "--skip-pdf-check",
        action="store_true",
        help="跳过本地 PDF 文件读取与原文匹配（仅用于无 PDF 缓存的 CI 环境）",
    )

    build_cmd = sub.add_parser("build", help="校验并生成前端消费数据包 web/src/data/site-data.json")
    build_cmd.add_argument(
        "--skip-pdf-check",
        action="store_true",
        help="跳过本地 PDF 文件读取与原文匹配",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "collect":
        return run_collect(locked=args.locked, refresh=args.refresh)
    if args.command == "sections":
        return run_sections()
    if args.command == "verify":
        return run_verify(skip_pdf_check=args.skip_pdf_check)
    if args.command == "build":
        return run_build(skip_pdf_check=args.skip_pdf_check)
    return 1


if __name__ == "__main__":
    sys.exit(main())
