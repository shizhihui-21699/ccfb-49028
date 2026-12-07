"""装窑引擎单元测试：python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from kiln import engine
from kiln.server import make_server

# 12 件样品的一窑合法摆法（高件全在底层且互不封堵；每层均 <=15kg）
FULL_LAYOUT = [
    ("p07", 0, 0, 0), ("p08", 0, 1, 0), ("p01", 0, 2, 0),
    ("p04", 0, 0, 1),
    ("p10", 1, 1, 1), ("p11", 1, 2, 1), ("p12", 1, 0, 2),
    ("p09", 1, 1, 2), ("p06", 1, 2, 2),
    ("p02", 2, 0, 1), ("p05", 2, 1, 1), ("p03", 2, 2, 1),
]


def body(placements):
    return {"placements": [
        {"pieceId": pid, "layer": l, "col": c, "row": r}
        for pid, l, c, r in placements
    ]}


class ConfigTests(unittest.TestCase):
    def test_sample_pieces(self):
        payload = engine.config_payload()
        self.assertEqual(len(payload["pieces"]), 12)
        self.assertEqual(payload["kiln"]["shelfCapacityKg"], 15.0)
        for p in payload["pieces"]:
            self.assertIn(p["glaze"], payload["glazes"])
        # 温差定数
        self.assertEqual(payload["kiln"]["layerOffsets"], [20, 0, -16])
        self.assertEqual(payload["kiln"]["rowOffsets"], [12, 0, -8])

    def test_temperature_offsets_are_constants(self):
        # 底层近火口最热：+20 +12 = +32
        self.assertEqual(engine._slot_offset(0, 0), 32)
        # 顶层远火口最冷：-16 -8 = -24
        self.assertEqual(engine._slot_offset(2, 2), -24)


class ValidationTests(unittest.TestCase):
    def test_valid_full_layout(self):
        result = engine.evaluate_kiln(body(FULL_LAYOUT)["placements"])
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["stats"]["pieceCount"], 12)

    def test_overweight_shelf_rejected(self):
        # 4.2+3.8+3.4+2.8+2.6 = 16.8kg > 15kg，全放底层不同窑位
        heavy = [("p07", 0, 0, 0), ("p10", 0, 1, 0), ("p04", 0, 2, 0),
                 ("p01", 0, 0, 1), ("p09", 0, 1, 1)]
        result = engine.evaluate_kiln(body(heavy)["placements"])
        self.assertFalse(result["ok"])
        self.assertTrue(any("承重" in e for e in result["errors"]))

    def test_duplicate_slot_rejected(self):
        dup = [("p02", 1, 0, 0), ("p05", 1, 0, 0)]
        result = engine.evaluate_kiln(body(dup)["placements"])
        self.assertFalse(result["ok"])
        self.assertTrue(any("窑位" in e for e in result["errors"]))

    def test_duplicate_piece_rejected(self):
        dup = [("p02", 1, 0, 0), ("p02", 1, 1, 0)]
        result = engine.evaluate_kiln(body(dup)["placements"])
        self.assertFalse(result["ok"])
        self.assertTrue(any("重复摆放" in e for e in result["errors"]))

    def test_tall_piece_blocks_slot_above(self):
        placements = body([("p01", 0, 0, 0), ("p02", 1, 0, 0)])["placements"]
        result = engine.evaluate_kiln(placements)
        self.assertFalse(result["ok"])
        self.assertTrue(any("封堵" in e for e in result["errors"]))

    def test_tall_piece_on_top_layer_does_not_need_blocking(self):
        # 顶层高件上面没有窑位，不封堵任何位置
        result = engine.evaluate_kiln(body([("p08", 2, 0, 0)])["placements"])
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["blockedSlots"], [])

    def test_blocked_slot_listed(self):
        result = engine.evaluate_kiln(body([("p07", 0, 0, 0)])["placements"])
        self.assertTrue(result["ok"])
        self.assertIn([1, 0, 0], result["blockedSlots"])

    def test_empty_kiln_rejected(self):
        result = engine.evaluate_kiln([])
        self.assertFalse(result["ok"])
        self.assertTrue(any("为空" in e for e in result["errors"]))

    def test_unknown_piece_and_out_of_range(self):
        bad = [
            {"pieceId": "nope", "layer": 0, "col": 0, "row": 0},
            {"pieceId": "p02", "layer": 9, "col": 0, "row": 0},
        ]
        result = engine.evaluate_kiln(bad)
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["errors"]), 2)


class AtmosphereTests(unittest.TestCase):
    def test_oxidation_wins_by_value_on_full_layout(self):
        result = engine.evaluate_kiln(body(FULL_LAYOUT)["placements"])
        self.assertTrue(result["ok"])
        atm = result["atmosphere"]
        # 氧化阵营（p07-p12）7960 > 还原阵营（p01-p06）6110
        self.assertEqual(atm["winner"], "oxidation")
        self.assertEqual(atm["oxidationValue"], 7960)
        self.assertEqual(atm["reductionValue"], 6110)
        # 让步警告必须点名青釉/钧釉
        warn_text = " ".join(w["text"] for w in result["warnings"])
        self.assertIn("气氛让步", warn_text)
        self.assertIn("青釉", warn_text)

    def test_reduction_wins_when_only_celadon_loaded(self):
        # p01 高件放底层，另两件放顶层避开封堵
        celadon = [("p01", 0, 0, 0), ("p02", 2, 0, 0), ("p03", 2, 1, 0)]
        result = engine.evaluate_kiln(body(celadon)["placements"])
        self.assertEqual(result["atmosphere"]["winner"], "reduction")
        # 全员满足气氛，不应有气氛让步警告
        self.assertFalse(any("气氛让步" in w["text"] for w in result["warnings"]))

    def test_tie_goes_to_reduction(self):
        tied_pieces = [
            {"id": "a", "name": "甲", "glaze": "celadon", "weight": 1, "height": 5, "value": 100},
            {"id": "b", "name": "乙", "glaze": "white", "weight": 1, "height": 5, "value": 100},
        ]
        with patch.object(engine, "PIECES", tied_pieces):
            result = engine.evaluate_kiln(body([
                ("a", 0, 0, 0), ("b", 0, 1, 0)
            ])["placements"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["atmosphere"]["winner"], "reduction")
        self.assertIn("同值", result["atmosphere"]["reason"])


class SetpointTests(unittest.TestCase):
    def test_full_coverage_possible_for_celadon_trio(self):
        # 青釉温区 1280–1310：底层近火口偏移 +32 → 有效 [1248,1278]；
        # 中层中行偏移 0 → [1280,1310]；顶层中行偏移 -16 → [1296,1326]
        # p01 为高件放底层（另两件放顶层不被封堵）
        celadon = [("p01", 0, 0, 0), ("p02", 1, 1, 1), ("p03", 2, 1, 1)]
        result = engine.evaluate_kiln(body(celadon)["placements"])
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["stats"]["coverageRatio"], 1.0)
        self.assertFalse(any("偏差" in w["text"] for w in result["warnings"]))

    def test_uncovered_piece_reports_deviation(self):
        # 两个有效温区互不相交的组合：
        # p02 青釉在底层近火口：有效 [1248,1278]；
        # p09 结晶釉在顶层远火口：釉区 1290–1320，偏移 -24 → [1314,1344]；
        # p11 白釉在中层中行：有效 [1260,1300]。
        # 扫描必偏向高货值一侧，另一侧至少一件覆盖不到。
        layout = [("p02", 0, 0, 0), ("p09", 2, 2, 2), ("p11", 1, 1, 1)]
        result = engine.evaluate_kiln(body(layout)["placements"])
        self.assertTrue(result["ok"], result["errors"])
        uncovered = [d for d in result["placementDetails"] if not d["covered"]]
        self.assertTrue(uncovered, "应当至少有一件坯不在设定温区内")
        for d in uncovered:
            self.assertGreater(d["deviation"], 0)
        names = " ".join(d["name"] for d in uncovered)
        self.assertTrue(any(n in names for n in ("青釉茶碗", "结晶釉茶盘")))
        self.assertTrue(any("偏差" in w["text"] for w in result["warnings"]))

    def test_setpoint_within_allowed_band(self):
        result = engine.evaluate_kiln(body(FULL_LAYOUT)["placements"])
        self.assertTrue(engine.SETPOINT_MIN <= result["setpoint"] <= engine.SETPOINT_MAX)

    def test_tall_piece_effective_offset(self):
        # p01 高 32cm，放底层近火口：偏移 +32，再减 25 → 有效偏移 +7
        result = engine.evaluate_kiln(body([("p01", 0, 0, 0)])["placements"])
        detail = result["placementDetails"][0]
        self.assertTrue(detail["tall"])
        self.assertEqual(detail["tallPenalty"], 25)
        self.assertEqual(detail["effectiveOffset"], 7)
        self.assertTrue(any("高件" in w["text"] for w in result["warnings"]))


class CurveTests(unittest.TestCase):
    def _curve(self, winner_layout):
        result = engine.evaluate_kiln(body(winner_layout)["placements"])
        self.assertTrue(result["ok"], result["errors"])
        return result["curve"], result["setpoint"]

    def test_reduction_curve_has_reduction_segment(self):
        # p01 高件放底层，另两件放顶层避开封堵
        celadon = [("p01", 0, 0, 0), ("p02", 2, 0, 0), ("p03", 2, 1, 0)]
        curve, setpoint = self._curve(celadon)
        atms = [s["atm"] for s in curve["segments"]]
        self.assertIn("reduction", atms)
        red = next(s for s in curve["segments"] if s["atm"] == "reduction")
        self.assertEqual(red["fromTemp"], 1050)
        self.assertEqual(red["toTemp"], setpoint)
        # 时间严格递增；到设定温前温度单调不减，之后单调不增（冷却）
        pts = curve["points"]
        for a, b in zip(pts, pts[1:]):
            self.assertGreater(b["min"], a["min"])
        peak_idx = max(range(len(pts)), key=lambda i: pts[i]["temp"])
        for a, b in zip(pts[:peak_idx + 1], pts[1:peak_idx + 1]):
            self.assertGreaterEqual(b["temp"], a["temp"])
        for a, b in zip(pts[peak_idx:], pts[peak_idx + 1:]):
            self.assertLessEqual(b["temp"], a["temp"])

    def test_oxidation_curve_has_no_reduction(self):
        white = [("p10", 0, 0, 0), ("p11", 1, 0, 0), ("p12", 2, 0, 0)]
        curve, _ = self._curve(white)
        self.assertNotIn("reduction", [s["atm"] for s in curve["segments"]])

    def test_curve_starts_at_0_room_temp_and_ends_at_200(self):
        curve, _ = self._curve(FULL_LAYOUT)
        self.assertEqual(curve["points"][0]["temp"], 0)
        self.assertEqual(curve["points"][-1]["temp"], 200)
        self.assertGreater(curve["totalMin"], 1000)

    def test_reduction_length_eats_soak_time(self):
        # 同样青釉组合，设定温越高还原段越长、保温应越短
        low = engine._build_curve(1250, "reduction")
        high = engine._build_curve(1330, "reduction")
        self.assertLess(high[2]["meta"]["soakMin"], low[2]["meta"]["soakMin"])

    def test_soak_floor_warning_at_high_setpoint(self):
        points, segments, info = engine._build_curve(1340, "reduction")
        self.assertEqual(info["meta"]["soakMin"], engine.SOAK_MIN)
        self.assertTrue(any("压到下限" in w for w in info["warnings"]))

    def test_segment_times_are_continuous(self):
        points, segments, _ = engine._build_curve(1300, "reduction")
        for prev, nxt in zip(segments, segments[1:]):
            self.assertAlmostEqual(prev["toMin"], nxt["fromMin"])
        self.assertAlmostEqual(segments[-1]["toMin"], points[-1]["min"])

    def test_soak_held_within_band_under_oxidation(self):
        points, segments, info = engine._build_curve(1300, "oxidation")
        soak = next(s for s in segments if s["name"] == "高火保温")
        self.assertEqual(soak["fromTemp"], soak["toTemp"])
        self.assertGreaterEqual(info["meta"]["soakMin"], engine.SOAK_MIN - 1e-9)
        self.assertLessEqual(info["meta"]["soakMin"], engine.SOAK_MAX + 1e-9)


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.httpd = make_server("127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        import threading
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def _url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def test_config_endpoint(self):
        import urllib.request
        with urllib.request.urlopen(self._url("/api/config"), timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(len(data["pieces"]), 12)

    def test_evaluate_endpoint_ok(self):
        import urllib.request
        req = urllib.request.Request(
            self._url("/api/evaluate"),
            data=json.dumps(body(FULL_LAYOUT)).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertIn("curve", data)

    def test_evaluate_endpoint_validation_error(self):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(
            self._url("/api/evaluate"),
            data=json.dumps(body([("p02", 1, 0, 0), ("p05", 1, 0, 0)])).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 422)
        data = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertFalse(data["ok"])
        ctx.exception.close()

    def test_bad_json_returns_400(self):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(
            self._url("/api/evaluate"),
            data=b"{not-json",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.read()
        ctx.exception.close()

    def test_static_index_served(self):
        import urllib.request
        with urllib.request.urlopen(self._url("/"), timeout=5) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn("装窑助手", html)

    def test_path_traversal_blocked(self):
        import http.client
        # urllib 会在客户端规范化 ..，这里用原始请求路径测试服务端防护
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/static/../engine.py")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 404)
        resp.read()
        conn.close()


if __name__ == "__main__":
    unittest.main()
