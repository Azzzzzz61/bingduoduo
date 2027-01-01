"""饼多多统一命令行入口（python3 -m bingduoduo <子命令>）。"""

from __future__ import annotations

import argparse
import subprocess
import sys

import requests
from jsonschema import ValidationError

from .build import run_build
from .cache_gc import run_cache_gc
from .collect import lookup_company, run_collect
from .config import PILOT_PATH, load_config
from .sections import run_sections
from .sync import merge_companies, run_sync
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
    verify_cmd.add_argument(
        "--workers",
        type=int,
        default=None,
        help="并行校验进程数（默认 min(6, CPU 核数)，设为 1 强制单进程）",
    )

    gc_cmd = sub.add_parser("cache-gc", help="安全清理未被引用的孤儿 PDF、sidecar 与孤儿切片（默认演练模式）")
    gc_cmd.add_argument(
        "--apply",
        action="store_true",
        help="真正执行删除（不传则仅 dry-run 打印清单与可释放空间）",
    )

    build_cmd = sub.add_parser("build", help="校验并生成前端消费数据包 web/public/data")
    build_cmd.add_argument(
        "--skip-pdf-check",
        action="store_true",
        help="跳过本地 PDF 文件读取与原文匹配",
    )

    add = sub.add_parser("add-company", help="核对巨潮公司身份并登记")
    add.add_argument("code")
    add.add_argument("--market", default="A股", choices=["A股"])
    sub.add_parser("add-pilot", help="仅登记试点公司")
    sync = sub.add_parser("sync", help="增量下载、抽取、核验并发布")
    sync.add_argument("--pilot", action="store_true", help="仅同步试点名单，核验后合并")
    sync.add_argument("--dry-run", action="store_true", help="免费切片估算，不发布")
    sync.add_argument("--limit", type=int, help="最多处理几家公司")
    sync.add_argument("--workers", type=int, choices=range(1, 11), default=5, help="模型并发数，默认 5")
    route = sync.add_mutually_exclusive_group()
    route.add_argument("--core-only-ledger", action="store_true", default=True, help="仅逐条核对硬目标（默认）")
    route.add_argument("--full-ledger", dest="core_only_ledger", action="store_false", help="逐条核对全部计划")
    sync.add_argument("--force", action="store_true", help="重新抽取选中公司，人工锁定项仅生成候选")
    sync.add_argument("--max-cost-rmb", help="本次模型费用上限（元），含全部重试预留")
    sync.add_argument("--agent-dir", help="本地 Antigravity 代理抽取工作区目录（零 API 现金，导出任务与严格核验回包）")
    sync.add_argument("--no-publish", action="store_true", help="仅核验并写入标准断点，不触发原子发布")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "sync":
            options = {}
            if args.workers != 5:
                options["max_workers"] = args.workers
            if not args.core_only_ledger:
                options["core_only_ledger"] = False
            if args.agent_dir:
                options["agent_dir"] = args.agent_dir
            if args.no_publish:
                options["publish"] = False
            return run_sync(pilot=args.pilot, dry_run=args.dry_run, limit=args.limit,
                            force=args.force, max_cost_rmb=args.max_cost_rmb, **options)
        if args.command in ("add-company", "add-pilot"):
            companies = (load_config(PILOT_PATH).companies if args.command == "add-pilot" else
                         (lookup_company(args.code, args.market),))
            merge_companies(companies)
            print("已登记，请运行 make sync 补齐年报并核验。")
            return 0
        if args.command == "verify":
            return run_verify(skip_pdf_check=args.skip_pdf_check, workers=args.workers)
        if args.command == "cache-gc":
            return run_cache_gc(apply=args.apply)
    except (ValueError, RuntimeError, OSError, KeyError, ValidationError,
            requests.RequestException, subprocess.CalledProcessError) as exc:
        print(f"执行失败：{exc}", file=sys.stderr)
        return 1
    if args.command == "collect":
        return run_collect(locked=args.locked, refresh=args.refresh)
    if args.command == "sections":
        return run_sections()
    if args.command == "build":
        return run_build(skip_pdf_check=args.skip_pdf_check)
    return 1


if __name__ == "__main__":
    sys.exit(main())
