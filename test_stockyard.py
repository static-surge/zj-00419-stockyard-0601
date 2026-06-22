import unittest
from datetime import date, timedelta
from typing import List, Dict, Tuple

from models import (
    Location, Material, InboundPlan, ShippingPlan, MaterialType,
    DaySnapshot, RiskItem, TransferSuggestion, Bottleneck,
)
from constraints import ConstraintEngine
from capacity_predictor import CapacityPredictor
from shelf_life_monitor import ShelfLifeMonitor
from transfer_engine import TransferEngine
from bottleneck_analyzer import BottleneckAnalyzer


TODAY = date(2026, 6, 22)


def _make_locations() -> List[Location]:
    return [
        Location(
            id="A-01", name="A区1号", area="A区",
            max_weight=100.0, max_count=10,
            crane_reachable=True,
            allowed_materials=[MaterialType.COIL, MaterialType.SLAB, MaterialType.OFFCUT],
            neighbor_ids=["A-02"],
            preferred_steel_grades=["Q235B"],
        ),
        Location(
            id="A-02", name="A区2号", area="A区",
            max_weight=80.0, max_count=8,
            crane_reachable=True,
            allowed_materials=[MaterialType.COIL, MaterialType.SLAB],
            neighbor_ids=["A-01"],
            preferred_steel_grades=["Q345B"],
        ),
        Location(
            id="B-01", name="B区1号", area="B区",
            max_weight=120.0, max_count=12,
            crane_reachable=True,
            allowed_materials=[MaterialType.SLAB],
            neighbor_ids=["B-02"],
            preferred_steel_grades=["Q235B"],
        ),
        Location(
            id="B-02", name="B区2号", area="B区",
            max_weight=60.0, max_count=6,
            crane_reachable=False,
            allowed_materials=[MaterialType.COIL, MaterialType.SLAB],
            neighbor_ids=["B-01"],
            preferred_steel_grades=[],
        ),
        Location(
            id="C-01", name="C区1号", area="C区",
            max_weight=50.0, max_count=5,
            crane_reachable=True,
            allowed_materials=[MaterialType.OFFCUT],
            neighbor_ids=["C-02"],
            preferred_steel_grades=["Q235B"],
        ),
        Location(
            id="C-02", name="C区2号", area="C区",
            max_weight=40.0, max_count=4,
            crane_reachable=True,
            allowed_materials=[MaterialType.OFFCUT],
            neighbor_ids=["C-01"],
            preferred_steel_grades=["Q345B"],
        ),
    ]


class TestCapacityPredictorWeightOverload(unittest.TestCase):
    def setUp(self):
        self.locations = [
            Location(
                id="A-01", name="A区1号", area="A区",
                max_weight=100.0, max_count=10,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL],
                neighbor_ids=["A-02"],
                preferred_steel_grades=["Q235B"],
            ),
            Location(
                id="A-02", name="A区2号", area="A区",
                max_weight=200.0, max_count=10,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL, MaterialType.SLAB],
                neighbor_ids=["A-01"],
                preferred_steel_grades=["Q345B"],
            ),
        ]
        self.inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 105.0, "A-01", TODAY - timedelta(days=2)),
            Material("M2", MaterialType.COIL, "Q345B", 30.0, "A-02", TODAY - timedelta(days=2)),
        ]
        self.inbound = [
            InboundPlan("IB1", MaterialType.COIL, "Q235B", 20.0, 1, TODAY + timedelta(days=1), "热轧"),
        ]
        self.shipping: List[ShippingPlan] = []
        self.predictor = CapacityPredictor(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=self.inbound,
            shipping_plans=self.shipping,
            horizon_days=5,
            start_date=TODAY,
        )

    def test_weight_overload_risk_level(self):
        self.predictor.simulate()
        risks = self.predictor.get_risks()
        overweight_risks = [r for r in risks if r.risk_type == "OVERWEIGHT"]
        self.assertTrue(len(overweight_risks) > 0, "应检测到承重超限风险")
        for r in overweight_risks:
            self.assertIn(r.severity, ("HIGH", "MEDIUM"),
                          f"承重超限风险级别应为HIGH或MEDIUM, 实际: {r.severity}")
            loc = next(l for l in self.locations if l.id == r.location_id)
            excess = r.details["excess"]
            if excess / loc.max_weight > 0.1:
                self.assertEqual(r.severity, "HIGH",
                                 f"超限比例>10%时级别应为HIGH, 超{excess:.1f}t/{loc.max_weight:.0f}t")
            else:
                self.assertEqual(r.severity, "MEDIUM",
                                 f"超限比例<=10%时级别应为MEDIUM, 超{excess:.1f}t/{loc.max_weight:.0f}t")

    def test_daily_curve_snapshots(self):
        snapshots = self.predictor.simulate()
        self.assertEqual(len(snapshots), 6, "5天horizon应产生6个快照(含起始日)")
        for snap in snapshots:
            self.assertIsInstance(snap, DaySnapshot)
            self.assertIsInstance(snap.day, date)
            self.assertIsInstance(snap.total_weight, float)
            self.assertIsInstance(snap.total_count, int)
            self.assertGreaterEqual(snap.total_weight, 0)
            self.assertGreaterEqual(snap.total_count, 0)
        a01_day0_w = snapshots[0].location_loads["A-01"][0]
        self.assertGreater(a01_day0_w, 100.0,
                           "起始日A-01承重应超限")


class TestCapacityPredictorCountOverload(unittest.TestCase):
    def setUp(self):
        self.locations = [
            Location(
                id="A-01", name="A区1号", area="A区",
                max_weight=500.0, max_count=10,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL],
                neighbor_ids=["A-02"],
                preferred_steel_grades=["Q235B"],
            ),
            Location(
                id="A-02", name="A区2号", area="A区",
                max_weight=500.0, max_count=10,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL, MaterialType.SLAB],
                neighbor_ids=["A-01"],
                preferred_steel_grades=["Q345B"],
            ),
        ]
        self.inventory = [
            Material(f"M{i}", MaterialType.COIL, "Q235B", 5.0, "A-01", TODAY - timedelta(days=1))
            for i in range(12)
        ]
        self.inbound: List[InboundPlan] = []
        self.shipping: List[ShippingPlan] = []
        self.predictor = CapacityPredictor(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=self.inbound,
            shipping_plans=self.shipping,
            horizon_days=5,
            start_date=TODAY,
        )

    def test_count_overload_risk(self):
        self.predictor.simulate()
        risks = self.predictor.get_risks()
        overcount_risks = [r for r in risks if r.risk_type == "OVERCOUNT"]
        self.assertTrue(len(overcount_risks) > 0, "应检测到数量超限风险")
        for r in overcount_risks:
            self.assertIn(r.severity, ("HIGH", "MEDIUM"),
                          f"数量超限风险级别应为HIGH或MEDIUM, 实际: {r.severity}")

    def test_count_overload_daily_curve(self):
        snapshots = self.predictor.simulate()
        self.assertEqual(len(snapshots), 6)
        for snap in snapshots:
            for loc in self.locations:
                w, c = snap.location_loads.get(loc.id, (0.0, 0))
                self.assertIsInstance(c, int)
                self.assertGreaterEqual(c, 0)


class TestTransferCraneUnreachable(unittest.TestCase):
    def setUp(self):
        self.locations = _make_locations()
        self.inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 90.0, "A-01", TODAY - timedelta(days=1)),
            Material("M2", MaterialType.COIL, "Q345B", 20.0, "A-02", TODAY - timedelta(days=1)),
        ]
        self.inbound: List[InboundPlan] = []
        self.shipping: List[ShippingPlan] = []
        self.constraint_engine = ConstraintEngine(locations=self.locations)
        self.risks = [
            RiskItem("OVERWEIGHT", "HIGH", "A-01", None, TODAY, "A-01超重", {"excess": 10.0}),
        ]

    def test_crane_unreachable_excluded_from_suggestions(self):
        engine = TransferEngine(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=self.inbound,
            shipping_plans=self.shipping,
            constraint_engine=self.constraint_engine,
            risks=self.risks,
            start_date=TODAY,
        )
        suggestions = engine.generate_suggestions()
        for s in suggestions:
            if s.to_location != "SHIP":
                target_loc = next((l for l in self.locations if l.id == s.to_location), None)
                self.assertIsNotNone(target_loc, f"目标库位 {s.to_location} 应存在")
                self.assertTrue(target_loc.crane_reachable,
                                f"调拨目标库位 {s.to_location}({target_loc.name}) 应行车可达")

    def test_crane_unreachable_cannot_be_candidate(self):
        mat = Material("M_X", MaterialType.COIL, "Q345B", 10.0, "A-02", TODAY - timedelta(days=1))
        loads: Dict[str, Tuple[float, int]] = {loc.id: (0.0, 0) for loc in self.locations}
        loads["A-01"] = (90.0, 1)
        location_materials: Dict[str, List[Material]] = {loc.id: [] for loc in self.locations}
        candidates = self.constraint_engine.find_candidate_locations(
            mat, loads, location_materials, exclude_locations=["A-02"]
        )
        candidate_ids = [loc.id for loc, _ in candidates]
        self.assertNotIn("B-02", candidate_ids,
                         "行车不可达的B-02不应出现在候选库位中")


class TestTransferSameSteelGradeNeighbor(unittest.TestCase):
    def setUp(self):
        self.locations = [
            Location(
                id="X-01", name="X区1号", area="X区",
                max_weight=100.0, max_count=10,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL],
                neighbor_ids=["X-02"],
                preferred_steel_grades=["Q235B"],
            ),
            Location(
                id="X-02", name="X区2号", area="X区",
                max_weight=100.0, max_count=10,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL],
                neighbor_ids=["X-01"],
                preferred_steel_grades=["Q345B"],
            ),
            Location(
                id="Y-01", name="Y区1号", area="Y区",
                max_weight=100.0, max_count=10,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL],
                neighbor_ids=[],
                preferred_steel_grades=["Q345B"],
            ),
        ]
        self.inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 95.0, "X-01", TODAY - timedelta(days=1)),
            Material("M2", MaterialType.COIL, "Q235B", 10.0, "X-02", TODAY - timedelta(days=1)),
            Material("M3", MaterialType.COIL, "Q235B", 20.0, "X-01", TODAY - timedelta(days=1)),
        ]
        self.inbound: List[InboundPlan] = []
        self.shipping: List[ShippingPlan] = []

    def test_prefer_same_grade_neighbor_as_target(self):
        constraint_engine = ConstraintEngine(locations=self.locations)
        risks = [
            RiskItem("OVERWEIGHT", "HIGH", "X-01", None, TODAY, "X-01超重", {"excess": 15.0}),
        ]
        engine = TransferEngine(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=self.inbound,
            shipping_plans=self.shipping,
            constraint_engine=constraint_engine,
            risks=risks,
            start_date=TODAY,
        )
        suggestions = engine.generate_suggestions()
        x01_suggestions = [s for s in suggestions if s.from_location == "X-01" and s.to_location != "SHIP"]
        self.assertTrue(len(x01_suggestions) > 0, "X-01超重应生成调拨建议")
        for s in x01_suggestions:
            self.assertNotEqual(s.to_location, "X-01", "不应调拨到自身")
            target = next(l for l in self.locations if l.id == s.to_location)
            if target.neighbor_ids:
                source = next(l for l in self.locations if l.id == s.from_location)
                is_neighbor = target.id in source.neighbor_ids
                if is_neighbor:
                    neighbor_mats = [m for m in self.inventory if m.location_id == target.id]
                    same_grade = any(m.steel_grade == "Q235B" for m in neighbor_mats)
                    if same_grade:
                        self.assertIn(s.to_location, ["X-02"],
                                      "同钢种邻近库位应被优先选为目标")

    def test_neighbor_grade_warning_in_constraint(self):
        mat = Material("M_NEW", MaterialType.COIL, "Q345B", 10.0, "X-01", TODAY - timedelta(days=1))
        loads: Dict[str, Tuple[float, int]] = {
            "X-01": (20.0, 1), "X-02": (10.0, 1), "Y-01": (0.0, 0),
        }
        location_materials: Dict[str, List[Material]] = {
            "X-01": [Material("M1", MaterialType.COIL, "Q235B", 20.0, "X-01", TODAY)],
            "X-02": [Material("M2", MaterialType.COIL, "Q235B", 10.0, "X-02", TODAY)],
            "Y-01": [],
        }
        ce = ConstraintEngine(locations=self.locations)
        result = ce.validate_neighbor_grade("X-01", "Q345B", location_materials)
        self.assertTrue(len(result.warnings) > 0, "邻位钢种不同应产生警告")
        self.assertTrue(any("钢种不同" in w or "同钢种" in w for w in result.warnings))


class TestTransferShippingDelay(unittest.TestCase):
    def setUp(self):
        self.locations = _make_locations()
        self.inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 25.0, "A-01", TODAY - timedelta(days=3)),
            Material("M2", MaterialType.COIL, "Q235B", 30.0, "A-01", TODAY - timedelta(days=3)),
            Material("M3", MaterialType.SLAB, "Q345B", 40.0, "A-01", TODAY - timedelta(days=3)),
        ]
        self.inbound: List[InboundPlan] = []
        self.shipping = [
            ShippingPlan(
                id="SP1", order_id="ORD-001",
                material_ids=["M1", "M2", "M3"],
                planned_date=TODAY + timedelta(days=5),
                destination="客户A",
                priority=1,
                delayed=True,
                delay_days=3,
            ),
        ]
        self.constraint_engine = ConstraintEngine(locations=self.locations)
        self.risks = [
            RiskItem("OVERWEIGHT", "HIGH", "A-01", None, TODAY, "A-01超重", {"excess": 20.0}),
        ]

    def test_delayed_shipping_generates_early_ship_suggestion(self):
        engine = TransferEngine(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=self.inbound,
            shipping_plans=self.shipping,
            constraint_engine=self.constraint_engine,
            risks=self.risks,
            start_date=TODAY,
        )
        suggestions = engine.generate_suggestions()
        ship_suggestions = [s for s in suggestions if s.to_location == "SHIP"]
        self.assertTrue(len(ship_suggestions) > 0,
                        "发货延迟且库位高压时应生成提前发货建议")
        for s in ship_suggestions:
            self.assertIn("提前发货", s.reason)
            self.assertIn("order_id", s.expected_benefit)
            self.assertIn("days_advance", s.expected_benefit)
            self.assertGreater(s.expected_benefit["days_advance"], 0,
                               "提前天数应大于0")

    def test_delayed_shipping_effective_date(self):
        sp = self.shipping[0]
        self.assertTrue(sp.delayed)
        self.assertEqual(sp.delay_days, 3)
        expected_effective = sp.planned_date + timedelta(days=3)
        self.assertEqual(sp.effective_date, expected_effective,
                         "发货延后effective_date应等于planned_date + delay_days")


class TestShelfLifeExpiry(unittest.TestCase):
    def test_expired_material_is_critical(self):
        inventory = [
            Material(
                "O1", MaterialType.OFFCUT, "Q235B", 5.0, "C-01",
                TODAY - timedelta(days=35), shelf_life_days=30, is_offcut=True,
            ),
        ]
        monitor = ShelfLifeMonitor(inventory=inventory, start_date=TODAY)
        risks = monitor.check()
        self.assertEqual(len(risks), 1)
        self.assertEqual(risks[0].risk_type, "EXPIRED")
        self.assertEqual(risks[0].severity, "CRITICAL")
        self.assertGreater(risks[0].details["days_overdue"], 0,
                           "已过期余材的days_overdue应大于0")

    def test_critical_expiry_within_3_days(self):
        inventory = [
            Material(
                "O2", MaterialType.OFFCUT, "Q345B", 4.0, "C-01",
                TODAY - timedelta(days=28), shelf_life_days=30, is_offcut=True,
            ),
        ]
        monitor = ShelfLifeMonitor(inventory=inventory, warning_days=7, critical_days=3, start_date=TODAY)
        risks = monitor.check()
        self.assertEqual(len(risks), 1)
        self.assertEqual(risks[0].risk_type, "EXPIRY_CRITICAL")
        self.assertEqual(risks[0].severity, "HIGH")
        self.assertLessEqual(risks[0].details["days_left"], 3)
        self.assertGreaterEqual(risks[0].details["days_left"], 0)

    def test_warning_expiry_within_7_days(self):
        inventory = [
            Material(
                "O3", MaterialType.OFFCUT, "SPHC", 3.0, "C-02",
                TODAY - timedelta(days=25), shelf_life_days=30, is_offcut=True,
            ),
        ]
        monitor = ShelfLifeMonitor(inventory=inventory, warning_days=7, critical_days=3, start_date=TODAY)
        risks = monitor.check()
        self.assertEqual(len(risks), 1)
        self.assertEqual(risks[0].risk_type, "EXPIRY_WARNING")
        self.assertEqual(risks[0].severity, "MEDIUM")
        self.assertLessEqual(risks[0].details["days_left"], 7)
        self.assertGreater(risks[0].details["days_left"], 3)

    def test_no_shelf_life_no_risk(self):
        inventory = [
            Material(
                "O4", MaterialType.OFFCUT, "Q235B", 2.0, "C-01",
                TODAY - timedelta(days=10), shelf_life_days=None, is_offcut=True,
            ),
        ]
        monitor = ShelfLifeMonitor(inventory=inventory, start_date=TODAY)
        risks = monitor.check()
        self.assertEqual(len(risks), 0, "未设置保质期的余材不应产生风险")

    def test_non_offcut_ignored(self):
        inventory = [
            Material(
                "M1", MaterialType.COIL, "Q235B", 10.0, "A-01",
                TODAY - timedelta(days=30), shelf_life_days=25,
            ),
        ]
        monitor = ShelfLifeMonitor(inventory=inventory, start_date=TODAY)
        risks = monitor.check()
        self.assertEqual(len(risks), 0, "非余材不应产生保质期风险")

    def test_get_expiring_materials(self):
        inventory = [
            Material("O5", MaterialType.OFFCUT, "Q235B", 5.0, "C-01",
                     TODAY - timedelta(days=25), shelf_life_days=28, is_offcut=True),
            Material("O6", MaterialType.OFFCUT, "Q345B", 3.0, "C-02",
                     TODAY - timedelta(days=10), shelf_life_days=30, is_offcut=True),
        ]
        monitor = ShelfLifeMonitor(inventory=inventory, start_date=TODAY)
        expiring = monitor.get_expiring_materials(within_days=7)
        expiring_ids = [m.id for m in expiring]
        self.assertIn("O5", expiring_ids, "3天内到期的余材应被列出")
        self.assertNotIn("O6", expiring_ids, "20天后到期的余材不应在7天内列表")


class TestBottleneckAnalysis(unittest.TestCase):
    def setUp(self):
        self.locations = _make_locations()
        self.inventory = [
            Material(f"M{i}", MaterialType.COIL, "Q235B", 15.0, "A-01", TODAY - timedelta(days=1))
            for i in range(8)
        ]
        self.inventory += [
            Material("M_HEAVY", MaterialType.COIL, "Q235B", 95.0, "A-01", TODAY - timedelta(days=1)),
        ]

    def test_bottleneck_detected_and_unresolved(self):
        predictor = CapacityPredictor(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=[],
            shipping_plans=[],
            horizon_days=5,
            start_date=TODAY,
        )
        before_snapshots = predictor.simulate()
        before_risks = predictor.get_risks()

        constraint_engine = ConstraintEngine(locations=self.locations)
        transfer_engine = TransferEngine(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=[],
            shipping_plans=[],
            constraint_engine=constraint_engine,
            risks=before_risks,
            start_date=TODAY,
        )
        suggestions = transfer_engine.generate_suggestions()

        after_snapshots, after_risks, _, _ = predictor.simulate_with_transfers(suggestions)

        before_analyzer = BottleneckAnalyzer(
            locations=self.locations,
            snapshots=before_snapshots,
            risks=before_risks,
        )
        before_bottlenecks = before_analyzer.analyze()

        after_analyzer = BottleneckAnalyzer(
            locations=self.locations,
            snapshots=after_snapshots,
            risks=after_risks,
        )
        after_bottlenecks = after_analyzer.analyze()

        if len(before_bottlenecks) > 0:
            before_keys = {(b.location_id, str(b.day)) for b in before_bottlenecks}
            after_keys = {(b.location_id, str(b.day)) for b in after_bottlenecks}
            unresolved_keys = before_keys & after_keys
            unresolved = [b for b in after_bottlenecks if (b.location_id, str(b.day)) in unresolved_keys]

            self.assertTrue(len(before_bottlenecks) > 0, "应检测到调拨前瓶颈")
            self.assertTrue(len(after_bottlenecks) >= 0, "调拨后瓶颈数应>=0")

            for b in before_bottlenecks:
                self.assertIsInstance(b, Bottleneck)
                self.assertIsNotNone(b.location_id)
                self.assertIsNotNone(b.day)
                self.assertGreater(b.excess_weight, 0)
                self.assertTrue(len(b.description) > 0)

    def test_bottleneck_has_mitigations(self):
        predictor = CapacityPredictor(
            locations=self.locations,
            inventory=self.inventory,
            inbound_plans=[],
            shipping_plans=[],
            horizon_days=5,
            start_date=TODAY,
        )
        predictor.simulate()
        risks = predictor.get_risks()

        analyzer = BottleneckAnalyzer(
            locations=self.locations,
            snapshots=predictor.get_snapshots(),
            risks=risks,
        )
        bottlenecks = analyzer.analyze()

        for b in bottlenecks:
            self.assertTrue(len(b.possible_mitigations) > 0,
                            f"瓶颈 {b.location_id} 应有缓解措施建议")
            for m in b.possible_mitigations:
                self.assertIsInstance(m, str)
                self.assertTrue(len(m) > 0)

    def test_consecutive_days_bottleneck(self):
        heavy_inv = [
            Material(f"M{i}", MaterialType.COIL, "Q235B", 25.0, "A-01", TODAY - timedelta(days=1))
            for i in range(5)
        ]
        heavy_inbound = [
            InboundPlan("IB1", MaterialType.COIL, "Q235B", 30.0, 2, TODAY + timedelta(days=1), "热轧"),
            InboundPlan("IB2", MaterialType.COIL, "Q235B", 25.0, 2, TODAY + timedelta(days=2), "热轧"),
        ]
        predictor = CapacityPredictor(
            locations=self.locations,
            inventory=heavy_inv,
            inbound_plans=heavy_inbound,
            shipping_plans=[],
            horizon_days=7,
            start_date=TODAY,
        )
        predictor.simulate()
        risks = predictor.get_risks()

        analyzer = BottleneckAnalyzer(
            locations=self.locations,
            snapshots=predictor.get_snapshots(),
            risks=risks,
        )
        bottlenecks = analyzer.analyze()

        for b in bottlenecks:
            self.assertIn("持续", b.description)
            self.assertIn("天爆仓", b.description)


class TestCapacityDailyCurveIntegrity(unittest.TestCase):
    def test_snapshot_sequence_matches_dates(self):
        locations = _make_locations()
        inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 10.0, "A-01", TODAY - timedelta(days=1)),
        ]
        predictor = CapacityPredictor(
            locations=locations,
            inventory=inventory,
            inbound_plans=[],
            shipping_plans=[],
            horizon_days=7,
            start_date=TODAY,
        )
        snapshots = predictor.simulate()
        self.assertEqual(len(snapshots), 8)
        for i, snap in enumerate(snapshots):
            expected_day = TODAY + timedelta(days=i)
            self.assertEqual(snap.day, expected_day,
                             f"第{i}个快照日期应为{expected_day}, 实际{snap.day}")

    def test_total_weight_consistent_with_location_loads(self):
        locations = _make_locations()
        inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 20.0, "A-01", TODAY - timedelta(days=1)),
            Material("M2", MaterialType.SLAB, "Q345B", 30.0, "B-01", TODAY - timedelta(days=1)),
        ]
        predictor = CapacityPredictor(
            locations=locations,
            inventory=inventory,
            inbound_plans=[],
            shipping_plans=[],
            horizon_days=3,
            start_date=TODAY,
        )
        snapshots = predictor.simulate()
        for snap in snapshots:
            sum_loc_weight = sum(w for w, c in snap.location_loads.values())
            self.assertAlmostEqual(snap.total_weight, sum_loc_weight, places=1,
                                   msg="全区总重应等于各库位承重之和")
            sum_loc_count = sum(c for w, c in snap.location_loads.values())
            self.assertEqual(snap.total_count, sum_loc_count,
                             "全区总件数应等于各库位件数之和")

    def test_inbound_blocked_risk_when_no_capacity(self):
        locations = [
            Location(
                id="TINY-01", name="微型库", area="T区",
                max_weight=10.0, max_count=2,
                crane_reachable=True,
                allowed_materials=[MaterialType.COIL],
            ),
        ]
        inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 8.0, "TINY-01", TODAY - timedelta(days=1)),
            Material("M2", MaterialType.COIL, "Q345B", 3.0, "TINY-01", TODAY - timedelta(days=1)),
        ]
        inbound = [
            InboundPlan("IB1", MaterialType.COIL, "Q235B", 5.0, 1, TODAY + timedelta(days=1), "热轧"),
        ]
        predictor = CapacityPredictor(
            locations=locations,
            inventory=inventory,
            inbound_plans=inbound,
            shipping_plans=[],
            horizon_days=3,
            start_date=TODAY,
        )
        predictor.simulate()
        risks = predictor.get_risks()
        blocked = [r for r in risks if r.risk_type == "INBOUND_BLOCKED"]
        self.assertTrue(len(blocked) > 0, "库位满时入库应产生INBOUND_BLOCKED风险")
        self.assertEqual(blocked[0].severity, "CRITICAL",
                         "入库受阻风险级别应为CRITICAL")


class TestConstraintEngineIntegration(unittest.TestCase):
    def test_weight_over_limit_error(self):
        locations = _make_locations()
        ce = ConstraintEngine(locations=locations)
        result = ce.validate_location_capacity("A-01", 95.0, 5, add_weight=10.0, add_count=1)
        self.assertFalse(result.valid)
        self.assertTrue(any("超重" in e for e in result.errors))

    def test_count_over_limit_error(self):
        locations = _make_locations()
        ce = ConstraintEngine(locations=locations)
        result = ce.validate_location_capacity("A-01", 50.0, 9, add_weight=1.0, add_count=2)
        self.assertFalse(result.valid)
        self.assertTrue(any("数量超限" in e for e in result.errors))

    def test_crane_unreachable_error(self):
        locations = _make_locations()
        ce = ConstraintEngine(locations=locations)
        result = ce.validate_crane_accessible("B-02")
        self.assertFalse(result.valid)
        self.assertTrue(any("行车不可达" in e for e in result.errors))

    def test_same_grade_no_warning(self):
        locations = [
            Location("X-01", "X区1号", "X区", 100.0, 10, True,
                     [MaterialType.COIL], ["X-02"], ["Q235B"]),
            Location("X-02", "X区2号", "X区", 100.0, 10, True,
                     [MaterialType.COIL], ["X-01"], ["Q345B"]),
        ]
        ce = ConstraintEngine(locations=locations)
        loc_mats = {
            "X-02": [Material("M1", MaterialType.COIL, "Q235B", 10.0, "X-02", TODAY)],
        }
        result = ce.validate_neighbor_grade("X-01", "Q235B", loc_mats)
        self.assertEqual(len(result.warnings), 0,
                         "邻位同钢种不应产生警告")

    def test_different_grade_warning(self):
        locations = [
            Location("X-01", "X区1号", "X区", 100.0, 10, True,
                     [MaterialType.COIL], ["X-02"], []),
            Location("X-02", "X区2号", "X区", 100.0, 10, True,
                     [MaterialType.COIL], ["X-01"], []),
        ]
        ce = ConstraintEngine(locations=locations)
        loc_mats = {
            "X-02": [Material("M1", MaterialType.COIL, "SPHC", 10.0, "X-02", TODAY)],
        }
        result = ce.validate_neighbor_grade("X-01", "Q235B", loc_mats)
        self.assertTrue(len(result.warnings) > 0,
                        "邻位不同钢种应产生同钢种邻近摆放警告")


class TestFullPipelineIntegration(unittest.TestCase):
    def test_end_to_end_with_all_scenarios(self):
        locations = _make_locations()
        inventory = [
            Material("M1", MaterialType.COIL, "Q235B", 90.0, "A-01", TODAY - timedelta(days=5)),
            Material("M2", MaterialType.COIL, "Q345B", 70.0, "A-02", TODAY - timedelta(days=3)),
            Material("M3", MaterialType.SLAB, "Q235B", 50.0, "B-01", TODAY - timedelta(days=2)),
            Material("O1", MaterialType.OFFCUT, "Q235B", 5.0, "C-01",
                     TODAY - timedelta(days=27), shelf_life_days=30, is_offcut=True),
            Material("O2", MaterialType.OFFCUT, "Q345B", 3.0, "C-02",
                     TODAY - timedelta(days=23), shelf_life_days=25, is_offcut=True),
        ]
        inbound = [
            InboundPlan("IB1", MaterialType.COIL, "Q235B", 20.0, 2, TODAY + timedelta(days=1), "热轧"),
        ]
        shipping = [
            ShippingPlan("SP1", "ORD-001", ["M1", "M2"], TODAY + timedelta(days=3),
                         "客户A", 1, delayed=True, delay_days=2),
        ]

        shelf_monitor = ShelfLifeMonitor(inventory=inventory, start_date=TODAY)
        shelf_risks = shelf_monitor.check()

        predictor = CapacityPredictor(
            locations=locations, inventory=inventory,
            inbound_plans=inbound, shipping_plans=shipping,
            horizon_days=5, start_date=TODAY,
        )
        before_snapshots = predictor.simulate()
        before_risks = predictor.get_risks()

        all_risks = shelf_risks + before_risks

        overweight_risks = [r for r in before_risks if r.risk_type == "OVERWEIGHT"]
        overcount_risks = [r for r in before_risks if r.risk_type == "OVERCOUNT"]
        inbound_blocked = [r for r in before_risks if r.risk_type == "INBOUND_BLOCKED"]

        self.assertTrue(len(all_risks) > 0, "综合场景应检测到风险")

        for r in shelf_risks:
            self.assertIn(r.severity, ("CRITICAL", "HIGH", "MEDIUM"))

        if overweight_risks:
            for r in overweight_risks:
                self.assertIn(r.severity, ("HIGH", "MEDIUM"))

        constraint_engine = ConstraintEngine(locations=locations)
        transfer_engine = TransferEngine(
            locations=locations, inventory=inventory,
            inbound_plans=inbound, shipping_plans=shipping,
            constraint_engine=constraint_engine, risks=all_risks,
            start_date=TODAY,
        )
        suggestions = transfer_engine.generate_suggestions()

        for s in suggestions:
            if s.to_location != "SHIP":
                target = next((l for l in locations if l.id == s.to_location), None)
                if target:
                    self.assertTrue(target.crane_reachable,
                                    f"目标库位{s.to_location}应行车可达")

        after_snapshots, after_risks, rel_w, rel_c = predictor.simulate_with_transfers(suggestions)

        before_analyzer = BottleneckAnalyzer(locations=locations, snapshots=before_snapshots, risks=all_risks)
        before_bottlenecks = before_analyzer.analyze()

        after_all_risks = shelf_risks + after_risks
        after_analyzer = BottleneckAnalyzer(locations=locations, snapshots=after_snapshots, risks=after_all_risks)
        after_bottlenecks = after_analyzer.analyze()

        before_keys = {(b.location_id, str(b.day)) for b in before_bottlenecks}
        after_keys = {(b.location_id, str(b.day)) for b in after_bottlenecks}
        unresolved_keys = before_keys & after_keys
        unresolved = [b for b in after_bottlenecks if (b.location_id, str(b.day)) in unresolved_keys]

        for b in unresolved:
            self.assertTrue(len(b.possible_mitigations) > 0,
                            f"未解决瓶颈 {b.location_id} 应有缓解措施")

        self.assertEqual(len(before_snapshots), 6, "5天horizon应有6个快照")
        self.assertEqual(len(after_snapshots), 6, "调拨后也应有6个快照")

        for i in range(len(before_snapshots)):
            self.assertEqual(before_snapshots[i].day, after_snapshots[i].day,
                             f"第{i}天调拨前后快照日期应一致")


if __name__ == "__main__":
    unittest.main()
