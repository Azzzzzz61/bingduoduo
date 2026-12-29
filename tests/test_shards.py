"""快照完整性、分片边界和精选包重算回归测试。"""

from __future__ import annotations

import copy
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from jsonschema import ValidationError

from bingduoduo.build import assemble_site_data, shards, write_shards
from bingduoduo.classifications import CAPCO, CSI, classify, digest, snapshots, validate_snapshot
from bingduoduo.config import CONFIG_PATH, compute_sha256, load_config, load_json
from bingduoduo.offline import bundle
from bingduoduo.schemas import validate_companies_config


class ClassificationTests(unittest.TestCase):
    def test_identity_and_coverage(self) -> None:
        codes = set(load_config().by_code())
        self.assertEqual(len(codes), 200)
        capco, csi = snapshots()
        self.assertEqual(codes, set(capco["mappings"]))
        self.assertEqual(codes, set(csi["mappings"]))
        self.assertEqual(len({row["sector_code"] for row in capco["mappings"].values()}), 19)
        self.assertEqual(len({row["industry_code"] for row in capco["mappings"].values()}), 82)
        self.assertEqual(Counter(csi["mappings"].values()),
                         {"沪深300": 131, "中证500": 37, "中证1000": 16, "其他": 16})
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
        self.assertEqual(manifest["summary"]["company_count"], 200)
        self.assertEqual(manifest["summary"]["report_count"], 1018)
        self.assertEqual(manifest["summary"]["plan_count"], 7003)
        self.assertEqual(manifest["summary"]["ledger_item_count"], 5658)
        self.assertEqual(len(directory), 200)
        self.assertEqual(len(directory), manifest["summary"]["company_count"])
        self.assertEqual(len(self.files), 206)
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
