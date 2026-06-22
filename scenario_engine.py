from datetime import date, timedelta
from typing import List, Dict, Optional, Tuple
from collections import defaultdict
from copy import deepcopy

from models import (
    Location, Material, InboundPlan, ShippingPlan, MaterialType,
    RiskItem, TransferSuggestion, Bottleneck, DaySnapshot,
    TransferComparison, ScenarioResult, TransferScenarioCoverage,
    ScenarioComparisonReport,
)
from logger import StockyardLogger
from constraints import ConstraintEngine
from capacity_predictor import CapacityPredictor
from shelf_life_monitor import ShelfLifeMonitor
from transfer_engine import TransferEngine
from bottleneck_analyzer import BottleneckAnalyzer


SCENARIO_DEFS = {
    "peak_inbound": {
        "name": "高峰入库",
        "description": "多批次集中入库导致库容紧张，模拟生产高峰期大量物料涌入的场景",
    },
    "shipping_delay": {
        "name": "发货延迟",
        "description": "多单发货延误导致库存积压，模拟物流受阻、客户延迟收货的场景",
    },
    "offcut_expiry": {
        "name": "余材集中到期",
        "description": "余材保质期集中到期，模拟大量余材即将滞留需紧急处理的场景",
    },
}


class ScenarioEngine:
    def __init__(
        self,
        locations: List[Location],
        inventory: List[Material],
        inbound_plans: List[InboundPlan],
        shipping_plans: List[ShippingPlan],
        horizon_days: int = 7,
        start_date: Optional[date] = None,
        logger: Optional[StockyardLogger] = None,
    ):
        self.base_locations = locations
        self.base_inventory = inventory
        self.base_inbound_plans = inbound_plans
        self.base_shipping_plans = shipping_plans
        self.horizon_days = horizon_days
        self.start_date = start_date or date.today()
        self.logger = logger

    def _log(self, level: str, msg: str):
        if self.logger:
            if level == "info":
                self.logger.info("SCENARIO", msg)
            elif level == "warn":
                self.logger.warn("SCENARIO", msg)
            elif level == "error":
                self.logger.error("SCENARIO", msg)

    def apply_peak_inbound(
        self,
        inbound_plans: List[InboundPlan],
    ) -> Tuple[List[InboundPlan], List[str]]:
        modified = list(inbound_plans)
        events = []
        peak_day = self.start_date + timedelta(days=1)
        peak_day2 = self.start_date + timedelta(days=2)

        extra_plans = [
            InboundPlan(
                id="PEAK-EX-001",
                material_type=MaterialType.COIL,
                steel_grade="Q235B",
                weight=150.0,
                count=12,
                planned_date=peak_day,
                source="热轧车间(高峰加排)",
                priority=3,
            ),
            InboundPlan(
                id="PEAK-EX-002",
                material_type=MaterialType.COIL,
                steel_grade="Q345B",
                weight=96.0,
                count=8,
                planned_date=peak_day,
                source="热轧车间(高峰加排)",
                priority=3,
            ),
            InboundPlan(
                id="PEAK-EX-003",
                material_type=MaterialType.SLAB,
                steel_grade="Q235B",
                weight=275.0,
                count=11,
                planned_date=peak_day2,
                source="连铸车间(高峰加排)",
                priority=3,
            ),
            InboundPlan(
                id="PEAK-EX-004",
                material_type=MaterialType.SLAB,
                steel_grade="Q345B",
                weight=312.0,
                count=12,
                planned_date=peak_day2,
                source="连铸车间(高峰加排)",
                priority=3,
            ),
            InboundPlan(
                id="PEAK-EX-005",
                material_type=MaterialType.COIL,
                steel_grade="SPHC",
                weight=75.0,
                count=7,
                planned_date=peak_day2,
                source="热轧车间(高峰加排)",
                priority=2,
            ),
        ]
        modified.extend(extra_plans)
        events.append(f"[{peak_day}] 热轧车间高峰加排: 钢卷Q235B x12(150t) + Q345B x8(96t)")
        events.append(f"[{peak_day2}] 连铸车间高峰加排: 板坯Q235B x11(275t) + Q345B x12(312t)")
        events.append(f"[{peak_day2}] 热轧车间高峰加排: 钢卷SPHC x7(75t)")
        self._log("info", f"高峰入库: 追加 {len(extra_plans)} 条入库计划")
        return modified, events

    def apply_shipping_delay(
        self,
        shipping_plans: List[ShippingPlan],
    ) -> Tuple[List[ShippingPlan], List[str]]:
        modified = []
        events = []
        delay_map = {0: 3, 1: 4, 2: 5}

        for i, sp in enumerate(shipping_plans):
            new_sp = ShippingPlan(
                id=sp.id,
                order_id=sp.order_id,
                material_ids=list(sp.material_ids),
                planned_date=sp.planned_date,
                destination=sp.destination,
                priority=sp.priority,
                delayed=True,
                delay_days=sp.delay_days + delay_map.get(i % 3, 3),
            )
            modified.append(new_sp)
            if not sp.delayed or sp.delay_days < new_sp.delay_days:
                events.append(
                    f"订单 {sp.order_id} 发货延迟 +{new_sp.delay_days - sp.delay_days}天, "
                    f"原计划{sp.effective_date} -> 延迟至{new_sp.effective_date}"
                )

        self._log("info", f"发货延迟: 修改 {len(modified)} 条发货计划")
        return modified, events

    def apply_offcut_expiry(
        self,
        inventory: List[Material],
    ) -> Tuple[List[Material], List[str]]:
        modified = []
        events = []
        expiry_day = self.start_date + timedelta(days=2)

        for mat in inventory:
            new_mat = Material(
                id=mat.id,
                type=mat.type,
                steel_grade=mat.steel_grade,
                weight=mat.weight,
                location_id=mat.location_id,
                inbound_date=mat.inbound_date,
                shelf_life_days=mat.shelf_life_days,
                order_id=mat.order_id,
                is_offcut=mat.is_offcut,
            )

            if mat.is_offcut or mat.type == MaterialType.OFFCUT:
                if mat.shelf_life_days is not None:
                    new_mat.shelf_life_days = max(2, int(mat.shelf_life_days * 0.5))
                else:
                    new_mat.shelf_life_days = 3

                days_left = new_mat.days_until_expiry(self.start_date)
                if days_left is not None:
                    events.append(
                        f"余材 {mat.id}({mat.steel_grade}, {mat.weight:.1f}t) "
                        f"保质期缩短至{new_mat.shelf_life_days}天, "
                        f"到期日{new_mat.expiry_date}, 剩余{days_left}天"
                    )

            modified.append(new_mat)

        extra_offcuts = [
            Material(
                id="O-EX-001",
                type=MaterialType.OFFCUT,
                steel_grade="Q235B",
                weight=6.5,
                location_id="C-01",
                inbound_date=self.start_date - timedelta(days=5),
                shelf_life_days=3,
                is_offcut=True,
            ),
            Material(
                id="O-EX-002",
                type=MaterialType.OFFCUT,
                steel_grade="Q345B",
                weight=5.8,
                location_id="C-01",
                inbound_date=self.start_date - timedelta(days=3),
                shelf_life_days=2,
                is_offcut=True,
            ),
            Material(
                id="O-EX-003",
                type=MaterialType.OFFCUT,
                steel_grade="SPHC",
                weight=4.2,
                location_id="C-02",
                inbound_date=self.start_date - timedelta(days=4),
                shelf_life_days=3,
                is_offcut=True,
            ),
            Material(
                id="O-EX-004",
                type=MaterialType.OFFCUT,
                steel_grade="Q235B",
                weight=3.8,
                location_id="C-03",
                inbound_date=self.start_date - timedelta(days=2),
                shelf_life_days=2,
                is_offcut=True,
            ),
        ]
        modified.extend(extra_offcuts)
        events.append(f"新增 {len(extra_offcuts)} 件余材, 保质期仅2-3天即将到期")
        self._log("info", f"余材集中到期: 修改 {sum(1 for m in inventory if m.is_offcut)} 件余材保质期, 新增 {len(extra_offcuts)} 件")
        return modified, events

    def _run_single_scenario(
        self,
        scenario_id: str,
        locations: List[Location],
        inventory: List[Material],
        inbound_plans: List[InboundPlan],
        shipping_plans: List[ShippingPlan],
        scenario_events: List[str],
    ) -> ScenarioResult:
        self._log("info", f"========== 开始推演情景: {SCENARIO_DEFS[scenario_id]['name']} ==========")

        constraint_engine = ConstraintEngine(locations=locations, logger=self.logger)

        shelf_monitor = ShelfLifeMonitor(
            inventory=inventory,
            warning_days=7,
            critical_days=3,
            start_date=self.start_date,
            logger=self.logger,
        )
        shelf_risks = shelf_monitor.check(horizon_days=self.horizon_days)

        predictor = CapacityPredictor(
            locations=locations,
            inventory=inventory,
            inbound_plans=inbound_plans,
            shipping_plans=shipping_plans,
            horizon_days=self.horizon_days,
            start_date=self.start_date,
            logger=self.logger,
        )
        before_snapshots = predictor.simulate()
        before_capacity_risks = predictor.get_risks()
        all_risks = shelf_risks + before_capacity_risks

        transfer_engine = TransferEngine(
            locations=locations,
            inventory=inventory,
            inbound_plans=inbound_plans,
            shipping_plans=shipping_plans,
            constraint_engine=constraint_engine,
            risks=all_risks,
            start_date=self.start_date,
            logger=self.logger,
        )
        suggestions = transfer_engine.generate_suggestions()

        after_snapshots, after_risks, released_weight, released_count = \
            predictor.simulate_with_transfers(suggestions)

        before_bottleneck_analyzer = BottleneckAnalyzer(
            locations=locations,
            snapshots=before_snapshots,
            risks=all_risks,
            logger=self.logger,
        )
        before_bottlenecks = before_bottleneck_analyzer.analyze()

        after_all_risks = shelf_risks + after_risks
        after_bottleneck_analyzer = BottleneckAnalyzer(
            locations=locations,
            snapshots=after_snapshots,
            risks=after_all_risks,
            logger=self.logger,
        )
        after_bottlenecks = after_bottleneck_analyzer.analyze()

        before_bn_keys = {(b.location_id, str(b.day)) for b in before_bottlenecks}
        after_bn_keys = {(b.location_id, str(b.day)) for b in after_bottlenecks}
        unresolved_keys = before_bn_keys & after_bn_keys
        unresolved_bottlenecks = [
            b for b in after_bottlenecks
            if (b.location_id, str(b.day)) in unresolved_keys
        ]

        comparison = TransferComparison(
            before_snapshots=before_snapshots,
            after_snapshots=after_snapshots,
            released_weight=released_weight,
            released_count=released_count,
            before_risks=all_risks,
            after_risks=after_all_risks,
            before_bottlenecks=before_bottlenecks,
            after_bottlenecks=after_bottlenecks,
            unresolved_bottlenecks=unresolved_bottlenecks,
        )

        key_events = list(scenario_events)
        for snap in before_snapshots:
            for evt in snap.events:
                key_events.append(f"[{snap.day}] {evt}")

        scenario_def = SCENARIO_DEFS[scenario_id]
        self._log("info", f"情景 {scenario_def['name']} 推演完成: "
                          f"风险{len(all_risks)}项, 调拨建议{len(suggestions)}条, "
                          f"瓶颈{len(after_bottlenecks)}个")

        return ScenarioResult(
            scenario_id=scenario_id,
            scenario_name=scenario_def["name"],
            description=scenario_def["description"],
            risks=all_risks,
            suggestions=suggestions,
            bottlenecks=after_bottlenecks,
            snapshots=before_snapshots,
            after_snapshots=after_snapshots,
            comparison=comparison,
            key_events=key_events,
        )

    def run_all_scenarios(self) -> ScenarioComparisonReport:
        self._log("info", "=" * 60)
        self._log("info", "多日情景对比分析启动")
        self._log("info", f"基础数据: 库位{len(self.base_locations)}个, "
                          f"库存{len(self.base_inventory)}件, "
                          f"入库计划{len(self.base_inbound_plans)}条, "
                          f"发货计划{len(self.base_shipping_plans)}条")

        scenario_results: List[ScenarioResult] = []

        # Scenario 1: peak_inbound
        peak_inbound, peak_events = self.apply_peak_inbound(self.base_inbound_plans)
        peak_result = self._run_single_scenario(
            "peak_inbound",
            list(self.base_locations),
            list(self.base_inventory),
            peak_inbound,
            list(self.base_shipping_plans),
            peak_events,
        )
        scenario_results.append(peak_result)

        # Scenario 2: shipping_delay
        delayed_shipping, delay_events = self.apply_shipping_delay(self.base_shipping_plans)
        delay_result = self._run_single_scenario(
            "shipping_delay",
            list(self.base_locations),
            list(self.base_inventory),
            list(self.base_inbound_plans),
            delayed_shipping,
            delay_events,
        )
        scenario_results.append(delay_result)

        # Scenario 3: offcut_expiry
        modified_inventory, expiry_events = self.apply_offcut_expiry(self.base_inventory)
        expiry_result = self._run_single_scenario(
            "offcut_expiry",
            list(self.base_locations),
            modified_inventory,
            list(self.base_inbound_plans),
            list(self.base_shipping_plans),
            expiry_events,
        )
        scenario_results.append(expiry_result)

        report = self._build_comparison_report(scenario_results)

        self._log("info", "=" * 60)
        self._log("info", "多日情景对比分析完成")
        self._log("info", f"通用调拨建议(全部情景有效): {len(report.universal_suggestions)} 条")
        self._log("info", f"情景特定建议: " +
                  ", ".join(f"{k}:{len(v)}条" for k, v in report.scenario_specific_suggestions.items()))
        self._log("info", f"综合优先级建议: {len(report.comprehensive_priority_suggestions)} 条")

        return report

    def _build_comparison_report(
        self,
        scenario_results: List[ScenarioResult],
    ) -> ScenarioComparisonReport:
        suggestion_by_material: Dict[str, Dict[str, TransferSuggestion]] = defaultdict(dict)

        for sr in scenario_results:
            for s in sr.suggestions:
                key = self._suggestion_key(s)
                suggestion_by_material[key][sr.scenario_id] = s

        all_scenario_ids = [sr.scenario_id for sr in scenario_results]
        universal: List[TransferScenarioCoverage] = []
        specific: Dict[str, List[TransferScenarioCoverage]] = {sid: [] for sid in all_scenario_ids}

        for key, scenario_map in suggestion_by_material.items():
            first_s = next(iter(scenario_map.values()))
            coverage_ids = list(scenario_map.keys())
            is_universal = len(coverage_ids) == len(all_scenario_ids)

            avg_priority = sum(s.priority for s in scenario_map.values()) // len(scenario_map)
            boost = len(coverage_ids) * 15
            comprehensive_priority = avg_priority + boost

            coverage = TransferScenarioCoverage(
                material_id=first_s.material_id,
                from_location=first_s.from_location,
                to_location=first_s.to_location,
                reason=first_s.reason,
                priority=comprehensive_priority,
                expected_benefit=first_s.expected_benefit,
                scenario_ids=coverage_ids,
                is_universal=is_universal,
            )

            if is_universal:
                universal.append(coverage)
            else:
                for sid in coverage_ids:
                    specific[sid].append(coverage)

        comprehensive = list(universal)
        for sid, items in specific.items():
            comprehensive.extend(items)
        comprehensive.sort(key=lambda c: c.priority, reverse=True)

        risk_summary: Dict[str, Dict] = {}
        bottleneck_summary: Dict[str, Dict] = {}
        for sr in scenario_results:
            severity_counts: Dict[str, int] = defaultdict(int)
            type_counts: Dict[str, int] = defaultdict(int)
            for r in sr.risks:
                severity_counts[r.severity] += 1
                type_counts[r.risk_type] += 1
            risk_summary[sr.scenario_id] = {
                "total": len(sr.risks),
                "by_severity": dict(severity_counts),
                "by_type": dict(type_counts),
            }

            bottleneck_summary[sr.scenario_id] = {
                "total": len(sr.bottlenecks),
                "unresolved": len(sr.comparison.unresolved_bottlenecks) if sr.comparison else 0,
            }

        return ScenarioComparisonReport(
            scenarios=scenario_results,
            universal_suggestions=universal,
            scenario_specific_suggestions=specific,
            comprehensive_priority_suggestions=comprehensive,
            risk_summary_by_scenario=risk_summary,
            bottleneck_summary_by_scenario=bottleneck_summary,
        )

    @staticmethod
    def _suggestion_key(s: TransferSuggestion) -> str:
        return f"{s.material_id}|{s.from_location}|{s.to_location}"
