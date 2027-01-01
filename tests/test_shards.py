"""快照完整性、分片边界和精选包重算回归测试。"""

from __future__ import annotations

import base64
import copy
import gzip
import importlib.util
import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from jsonschema import ValidationError

from bingduoduo.build import assemble_site_data, shards, write_shards
from bingduoduo.classifications import CAPCO, CSI, classify, digest, snapshots, validate_snapshot
from bingduoduo.config import (
    CONFIG_PATH,
    ROOT,
    WEB_DATA_PATH,
    compute_sha256,
    load_config,
    load_json,
    normalize_text,
)
from bingduoduo.offline import bundle
from bingduoduo.schemas import LEDGER_STATUSES, validate_companies_config


class ClassificationTests(unittest.TestCase):
    def test_identity_and_coverage(self) -> None:
        codes = set(load_config().by_code())
        self.assertEqual(len(codes), 300)
        capco, csi = snapshots()
        self.assertEqual(codes, set(capco["mappings"]))
        self.assertEqual(codes, set(csi["mappings"]))
        self.assertEqual(len({row["sector_code"] for row in capco["mappings"].values()}), 19)
        self.assertEqual(len({row["industry_code"] for row in capco["mappings"].values()}), 83)
        self.assertEqual(Counter(csi["mappings"].values()),
                         {"沪深300": 181, "中证500": 63, "中证1000": 28, "其他": 28})
        for key in ("industry", "cap_tier"):
            raw = load_json(CONFIG_PATH)
            raw["companies"][0][key] = "无效"
            with self.assertRaises(ValidationError):
                validate_companies_config(raw)

    def test_snapshot_validation(self) -> None:
        capco, csi = snapshots()
        for source, standard in ((capco, CAPCO), (csi, CSI)):
            for key, value in (("as_of", "2026-02-31"), ("fetched_at", "2001-01-01T00:00:00+00:00"),
                               ("standard", "未知"), ("source", {}), ("mappings", {"123": "其他"})):
                bad = dict(source, **{key: value})
                del bad["sha256"]
                bad["sha256"] = digest(bad)
                with self.assertRaises((ValidationError, ValueError)):
                    validate_snapshot(bad, standard)
        csi["mappings"]["000002"] = "沪深300"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            validate_snapshot(csi, CSI)
        csi["mappings"]["000002"] = "无效"
        with self.assertRaises(ValidationError):
            validate_snapshot(csi, CSI)
        capco["mappings"]["000002"]["industry_name"] = "不一致"
        with self.assertRaises(ValueError):
            validate_snapshot(capco, CAPCO)

    def test_missing(self) -> None:
        capco, csi = snapshots()
        del capco["mappings"]["000002"], csi["mappings"]["000002"]
        row = classify("000002", capco, csi)
        self.assertEqual((row["industry_name"], row["sector_name"], row["index_tier"]),
                         ("未分类", "未分类", "其他"))
        with patch("bingduoduo.build.snapshots", return_value=(capco, csi)):
            export = shards(assemble_site_data())
        self.assertIn("未分类", [s["name"] for s in export["manifest.json"]["sectors"]])


class ShardTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = shards(assemble_site_data())
        write_shards(self.root, self.files)

    def test_files(self) -> None:
        manifest = self.files["manifest.json"]
        directory = self.files["directory.json"]
        self.assertNotIn("companies", manifest)
        self.assertEqual(manifest["summary"]["company_count"], 300)
        self.assertEqual(manifest["summary"]["report_count"], 1529)
        self.assertEqual(manifest["summary"]["plan_count"], 10104)
        self.assertEqual(manifest["summary"]["ledger_item_count"], 8127)
        self.assertEqual(len(directory), 300)
        self.assertEqual(len(directory), manifest["summary"]["company_count"])
        self.assertEqual(len(self.files), 306)
        self.assertEqual(len(self.files), 2 + len(directory) + len(manifest["execution_years"]))
        for company in directory:
            self.assertFalse({"ledgers", "plans_by_year", "reports"} & company.keys())
            detail = self.files[f"companies/{company['code']}.json"]
            self.assertTrue(detail["reports"] and detail["plans_by_year"])
            if company["code"] == "601688":
                self.assertEqual(detail["ledgers"], [])
            else:
                self.assertTrue(detail["ledgers"])
        for year, stats in manifest["annual_summary"].items():
            index = self.files[f"search/{year}.json"]
            self.assertEqual(len(index), stats["total"])
            self.assertFalse(any("plan_quote" in i for i in index))
            self.assertEqual(len(manifest["previews"][year]["ranking"]), min(5, stats["eligible_count"]))
        full = copy.deepcopy(self.files)
        fingerprint = full["manifest.json"].pop("version")
        self.assertEqual(digest(full), fingerprint)
        self.assertEqual(bundle(self.root), self.files)

    def test_deterministic(self) -> None:
        hashes = {k: compute_sha256(self.root / k) for k in self.files}
        write_shards(self.root, shards(assemble_site_data()))
        self.assertEqual(hashes, {str(p.relative_to(self.root)): compute_sha256(p)
                                  for p in self.root.rglob("*.json")})

    def test_scope(self) -> None:
        files = bundle(self.root, sector="房地产业", industry="房地产业", tier="其他",
                       codes="000002,600048")
        meta = files["manifest.json"]
        self.assertEqual(meta["summary"]["company_count"], 1)
        self.assertEqual(len(meta["sectors"]), 1)
        self.assertEqual(meta["markets"][0]["company_count"], 1)
        self.assertEqual([c["code"] for c in files["directory.json"]], ["000002"])
        self.assertNotIn("companies/600048.json", files)
        detail = files["companies/000002.json"]
        self.assertEqual(meta["summary"]["report_count"], len(detail["reports"]))
        for ledger in detail["ledgers"]:
            year = str(ledger["execution_year"])
            stats = ledger["stats"]
            self.assertEqual(meta["annual_summary"][year]["equal_weight_rate"], stats["hit_rate"])
            self.assertEqual({i["code"] for i in files[f"search/{year}.json"]}, {"000002"})
            preview = meta["previews"][year]
            self.assertEqual(preview["ranking"], [{"code": "000002", "position": 1}]
                             if stats["ranking_eligible"] else [])
            self.assertTrue(all(item["code"] == "000002" for item in preview["shifts"]))
        for kwargs in ({"tier": "未知"}, {"codes": "000002,123"}):
            with self.assertRaises(ValueError):
                bundle(self.root, **kwargs)

    @staticmethod
    def _derive_search(payload: dict[str, object]) -> dict[str, list[dict[str, object]]]:
        manifest = payload["manifest.json"]
        directory = payload["directory.json"]
        derived: dict[str, list[dict[str, object]]] = {
            f"search/{year}.json": [] for year in manifest["execution_years"]  # type: ignore[index]
        }
        for company in directory:  # type: ignore[union-attr]
            detail = payload[f"companies/{company['code']}.json"]
            for entry in detail["ledgers"]:  # type: ignore[index]
                key = f"search/{entry['execution_year']}.json"
                derived.setdefault(key, [])
                for item in entry["items"]:
                    derived[key].append({
                        "code": company["code"],
                        "id": item["id"],
                        "metric": item["metric"],
                        "target": item["target"],
                        "actual": item["actual"],
                        "status": item["status"],
                    })
        return derived

    def test_offline_proto_a_plus_gzip_search_equivalence_and_legacy_fallback(self) -> None:
        slim = bundle(self.root, include_search=False)
        self.assertFalse(any(k.startswith("search/") for k in slim))
        self.assertEqual(slim["manifest.json"], self.files["manifest.json"])
        self.assertEqual(slim["directory.json"], self.files["directory.json"])

        derived_full = self._derive_search(slim)
        for year in slim["manifest.json"]["execution_years"]:
            key = f"search/{year}.json"
            self.assertEqual(derived_full[key], self.files[key])
            real_path = WEB_DATA_PATH / key
            if real_path.exists():
                self.assertEqual(derived_full[key], load_json(real_path))

        out1 = self.root / "subset1.html"
        out2 = self.root / "subset2.html"
        env = {**os.environ, "PYTHON": sys.executable}
        for out_path in (out1, out2):
            subprocess.run(
                ["node", "web/build-offline.mjs", "--codes", "000002,600048", "--out", str(out_path)],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
        self.assertEqual(compute_sha256(out1), compute_sha256(out2))
        for out_path in (out1, out2):
            self.assertEqual(stat.S_IMODE(out_path.stat().st_mode), 0o644)

        html = out1.read_text(encoding="utf-8")
        gz_match = re.search(
            r'<script type="application/x-bingduoduo-gz" id="__bingduoduo_gz__">([A-Za-z0-9+/=]+)</script><script>(.*?)</script>',
            html,
            re.S,
        )
        self.assertIsNotNone(gz_match)
        gz_bytes = base64.b64decode(gz_match.group(1))
        self.assertEqual(gz_bytes[:2], b"\x1f\x8b")
        self.assertEqual(gz_bytes[4:8], b"\x00\x00\x00\x00")
        self.assertEqual(gz_bytes[9], 0xFF)

        decoded = json.loads(gzip.decompress(gz_bytes).decode("utf-8"))
        self.assertFalse(any(k.startswith("search/") for k in decoded))
        expected_subset = bundle(self.root, codes="000002,600048", include_search=True)
        derived_subset = self._derive_search(decoded)
        for year in decoded["manifest.json"]["execution_years"]:
            self.assertEqual(derived_subset[f"search/{year}.json"], expected_subset[f"search/{year}.json"])

        bootstrap = gz_match.group(2)
        self.assertIn('typeof DecompressionStream!=="function"', bootstrap)
        self.assertIn("当前浏览器版本过旧", bootstrap)
        # 在无 DecompressionStream 的模拟旧内核中运行 bootstrap，确认输出清晰中文升级提示且无异常。
        probe = (
            "const root = { innerHTML: '' };"
            "let removed = false;"
            "const gzEl = { parentNode: { removeChild() { removed = true; } } };"
            "globalThis.window = globalThis;"
            "globalThis.document = {"
            "  readyState: 'complete',"
            "  body: root,"
            "  getElementById(id) { return id === '__bingduoduo_gz__' ? gzEl : id === 'root' ? root : null; },"
            "  addEventListener() {},"
            "};"
            "delete globalThis.DecompressionStream;"
            + bootstrap
            + "console.log(JSON.stringify({ unsupported: !!window.__BINGDUODUO_UNSUPPORTED__, removed, html: root.innerHTML }));"
        )
        result = subprocess.run(
            ["node", "-e", probe],
            check=True,
            capture_output=True,
            text=True,
        )
        state = json.loads(result.stdout.strip())
        self.assertTrue(state["unsupported"])
        self.assertTrue(state["removed"])
        self.assertIn("当前浏览器版本过旧", state["html"])
        self.assertIn("Chrome", state["html"])
        self.assertIn("Safari", state["html"])
        self.assertIn("Edge", state["html"])

    def test_shard_permissions_are_0644(self) -> None:
        for path in self.root.rglob("*.json"):
            with self.subTest(path=str(path.relative_to(self.root))):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)

    def test_previews_and_directory_filter_placeholder_shifts(self) -> None:
        manifest = self.files["manifest.json"]
        directory = self.files["directory.json"]
        for year in manifest["execution_years"]:
            preview = manifest["previews"][str(year)]
            shifts = preview["shifts"]
            self.assertTrue(shifts)
            for item in shifts:
                self.assertNotEqual(item["topic"], "方向性计划")
                detail = self.files[f"companies/{item['code']}.json"]
                entry = next(e for e in detail["ledgers"] if e["execution_year"] == year)
                ts = entry["target_shift"]
                self.assertNotEqual(ts["topic"], "方向性计划")
                self.assertNotEqual(normalize_text(ts["before_quote"]), normalize_text(ts["next_quote"]))
            # 验证高兑现与低兑现预览结构及并列统计
            self.assertEqual(len(preview["ranking_high"]), len(preview["ranking"]))
            self.assertEqual(preview["ranking_meta"]["eligible_count"], manifest["annual_summary"][str(year)]["eligible_count"])
            for row in preview["ranking_high"]:
                self.assertGreaterEqual(row["tied_count"], 1)
                self.assertEqual(row["hit_rate"], row["H"] / row["D"])
            for row in preview["ranking_low"]:
                self.assertEqual(row["missed"], row["D"] - row["H"])
                self.assertGreater(row["missed"], 0)
        for company in directory:
            detail = self.files[f"companies/{company['code']}.json"]
            by_year = {str(e["execution_year"]): e for e in detail["ledgers"]}
            for y_str, brief_shift in company["shifts"].items():
                self.assertNotEqual(brief_shift["topic"], "方向性计划")
                ts = by_year[y_str]["target_shift"]
                self.assertNotEqual(normalize_text(ts["before_quote"]), normalize_text(ts["next_quote"]))

    def test_manifest_insights_coverage_and_conservation(self) -> None:
        manifest = self.files["manifest.json"]
        insights = manifest["insights"]
        self.assertEqual(
            set(insights.keys()),
            {"sectors", "industries", "index_tiers", "topics", "unverified_reasons", "lifetime_previews"},
        )
        total_items = manifest["summary"]["ledger_item_count"]
        total_q = sum(row["Q"] for row in manifest["annual_summary"].values())
        total_d = sum(row["D"] for row in manifest["annual_summary"].values())
        total_h = sum(row["H"] for row in manifest["annual_summary"].values())
        total_uv = manifest["summary"]["status_counts"]["待核实"]

        # 19 门类全覆盖与守恒
        sectors = insights["sectors"]
        self.assertEqual(len(sectors), 19)
        self.assertEqual(sum(s["company_count"] for s in sectors), 300)
        self.assertEqual(sum(s["total_items"] for s in sectors), total_items)
        self.assertEqual((sum(s["Q"] for s in sectors), sum(s["D"] for s in sectors), sum(s["H"] for s in sectors)),
                         (total_q, total_d, total_h))

        # 83 行业大类全覆盖、分级与守恒
        industries = insights["industries"]
        self.assertEqual(len(industries), 83)
        self.assertEqual(sum(i["company_count"] for i in industries), 300)
        self.assertEqual(sum(i["total_items"] for i in industries), total_items)
        self.assertEqual((sum(i["Q"] for i in industries), sum(i["D"] for i in industries), sum(i["H"] for i in industries)),
                         (total_q, total_d, total_h))
        for ind in industries:
            expected_tier = "primary" if ind["D"] >= 5 else ("small" if ind["D"] > 0 else "no_resolved")
            self.assertEqual(ind["sample_tier"], expected_tier)
            self.assertEqual(ind["single_company"], ind["company_count"] == 1)

        # 指数分层守恒
        tiers = insights["index_tiers"]
        self.assertEqual([t["tier"] for t in tiers], ["沪深300", "中证500", "中证1000", "其他"])
        self.assertEqual(sum(t["company_count"] for t in tiers), 300)
        self.assertEqual((sum(t["Q"] for t in tiers), sum(t["D"] for t in tiers), sum(t["H"] for t in tiers)),
                         (total_q, total_d, total_h))

        # 主题聚合守恒
        topics = insights["topics"]
        self.assertEqual(sum(t["total_items"] for t in topics), total_items)
        self.assertEqual((sum(t["Q"] for t in topics), sum(t["D"] for t in topics), sum(t["H"] for t in topics)),
                         (total_q, total_d, total_h))
        topic_names = {t["topic"] for t in topics}
        self.assertTrue({"营收/销售额", "产销/交付量", "利润/盈利", "研发/创新/新品", "产能/项目建设"} <= topic_names)

        # 待核实 4 类成因守恒
        uv_reasons = insights["unverified_reasons"]
        self.assertEqual(
            [r["reason"] for r in uv_reasons],
            ["年报未单独披露", "口径差异无法同口径核对", "仅披露定性进展缺验收结论", "其他"],
        )
        self.assertEqual(sum(r["count"] for r in uv_reasons), total_uv)
        self.assertAlmostEqual(sum(r["share"] for r in uv_reasons), 1.0, places=6)

        # 四年累计合并口径预览
        lp = insights["lifetime_previews"]
        self.assertGreater(lp["ranking_eligible_count"], 0)
        self.assertEqual(len(lp["top_delivery"]), min(8, lp["ranking_eligible_count"]))
        self.assertTrue(all(r["D"] >= 4 for r in lp["low_delivery"]))
        self.assertEqual(sum(lp["archetype_counts"].values()), 300)
        self.assertEqual(lp["directional_only_count"], lp["archetype_counts"]["directional_only"])
        cd = lp["consistent_downgrades"]
        self.assertGreaterEqual(cd["ge_2_years_count"], cd["all_4_years_count"])
        self.assertEqual(len(cd["all_4_years_companies"]), cd["all_4_years_count"])

    def test_directory_lifetime_fields_complete_and_consistent(self) -> None:
        required_keys = {
            "years_covered", "years_with_D", "total_items", "status_counts",
            "Q", "D", "H", "hit_rate", "numeric_plan_count", "numeric_plan_rate",
            "directional_rate", "unverified_rate", "ranking_eligible",
            "archetype", "downgrade_years", "real_shift_years",
        }
        directory = self.files["directory.json"]
        manifest = self.files["manifest.json"]
        for company in directory:
            lt = company["lifetime"]
            self.assertEqual(set(lt.keys()), required_keys)
            self.assertEqual(set(lt["status_counts"].keys()), set(LEDGER_STATUSES))
            self.assertEqual(sum(lt["status_counts"].values()), lt["total_items"])
            self.assertEqual(lt["ranking_eligible"], lt["D"] >= 2)
            self.assertIn(lt["archetype"], {"steady_doer", "low_delivery", "directional_only", "mixed"})
            self.assertEqual(lt["real_shift_years"], sorted(int(y) for y in company["shifts"]))
            self.assertLessEqual(lt["downgrade_years"], len(lt["real_shift_years"]))
            if lt["D"]:
                self.assertAlmostEqual(lt["hit_rate"], lt["H"] / lt["D"])
            else:
                self.assertIsNone(lt["hit_rate"])
        self.assertEqual(sum(c["lifetime"]["D"] for c in directory),
                         sum(row["D"] for row in manifest["annual_summary"].values()))
        self.assertEqual(sum(c["lifetime"]["H"] for c in directory),
                         sum(row["H"] for row in manifest["annual_summary"].values()))

    def test_schedule_script_uses_safe_verify_and_atomic_0644(self) -> None:
        spec = importlib.util.spec_from_file_location("schedule_script", ROOT / "scripts/schedule.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        plist_path = self.root / "com.bingduoduo.sync.plist"
        mod.write_schedule(plist_path)
        self.assertEqual(stat.S_IMODE(plist_path.stat().st_mode), 0o644)
        parsed = plistlib.loads(plist_path.read_bytes())
        self.assertEqual(parsed["ProgramArguments"], ["/usr/bin/make", "verify"])
        self.assertNotIn("sync", parsed["ProgramArguments"])
