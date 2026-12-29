"""快照完整性、分片边界和精选包重算回归测试。"""

from __future__ import annotations

import base64
import copy
import gzip
import json
import os
import re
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
from bingduoduo.config import CONFIG_PATH, ROOT, WEB_DATA_PATH, compute_sha256, load_config, load_json
from bingduoduo.offline import bundle
from bingduoduo.schemas import validate_companies_config


class ClassificationTests(unittest.TestCase):
    def test_identity_and_coverage(self) -> None:
        codes = set(load_config().by_code())
        self.assertEqual(len(codes), 240)
        capco, csi = snapshots()
        self.assertEqual(codes, set(capco["mappings"]))
        self.assertEqual(codes, set(csi["mappings"]))
        self.assertEqual(len({row["sector_code"] for row in capco["mappings"].values()}), 19)
        self.assertEqual(len({row["industry_code"] for row in capco["mappings"].values()}), 83)
        self.assertEqual(Counter(csi["mappings"].values()),
                         {"沪深300": 161, "中证500": 47, "中证1000": 16, "其他": 16})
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
        self.assertEqual(manifest["summary"]["company_count"], 240)
        self.assertEqual(manifest["summary"]["report_count"], 1223)
        self.assertEqual(manifest["summary"]["plan_count"], 8144)
        self.assertEqual(manifest["summary"]["ledger_item_count"], 6564)
        self.assertEqual(len(directory), 240)
        self.assertEqual(len(directory), manifest["summary"]["company_count"])
        self.assertEqual(len(self.files), 246)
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
