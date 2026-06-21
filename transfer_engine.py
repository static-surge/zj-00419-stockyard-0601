from datetime import date, timedelta
from typing import List, Dict, Tuple, Optional
from collections import defaultdict

from models import (
    Location, Material, InboundPlan, ShippingPlan,
    TransferSuggestion, RiskItem
)
from constraints import ConstraintEngine
from logger import StockyardLogger


class TransferEngine:
    def __init__(
        self,
        locations: List[Location],
        inventory: List[Material],
        inbound_plans: List[InboundPlan],
        shipping_plans: List[ShippingPlan],
        constraint_engine: ConstraintEngine,
        risks: List[RiskItem],
        start_date: Optional[date] = None,
        logger: Optional[StockyardLogger] = None,
    ):
        self.locations = locations
        self.location_map: Dict[str, Location] = {loc.id: loc for loc in locations}
        self.inventory = inventory
        self.inbound_plans = inbound_plans
        self.shipping_plans = shipping_plans
        self.constraint_engine = constraint_engine
        self.risks = risks
        self.start_date = start_date or date.today()
        self.logger = logger
        self.suggestions: List[TransferSuggestion] = []

    def _log(self, level: str, msg: str):
        if self.logger:
            if level == "info":
                self.logger.info("TRANSFER", msg)
            elif level == "warn":
                self.logger.warn("TRANSFER", msg)
            elif level == "error":
                self.logger.error("TRANSFER", msg)

    def _get_current_loads(self) -> Dict[str, Tuple[float, int]]:
        loads: Dict[str, Tuple[float, int]] = defaultdict(lambda: (0.0, 0))
        for loc in self.locations:
            loads[loc.id] = (0.0, 0)
        for mat in self.inventory:
            w, c = loads.get(mat.location_id, (0.0, 0))
            loads[mat.location_id] = (w + mat.weight, c + 1)
        return loads

    def _get_mats_by_location(self) -> Dict[str, List[Material]]:
        mats: Dict[str, List[Material]] = defaultdict(list)
        for m in self.inventory:
            mats[m.location_id].append(m)
        return mats

    def _get_shipping_date_map(self) -> Dict[str, date]:
        ship_map: Dict[str, date] = {}
        for sp in self.shipping_plans:
            for mid in sp.material_ids:
                ship_map[mid] = sp.effective_date
        return ship_map

    def generate_suggestions(self) -> List[TransferSuggestion]:
        self.suggestions = []
        self._log("info", "开始生成调拨建议...")

        loads = self._get_current_loads()
        mats_by_loc = self._get_mats_by_location()
        ship_date_map = self._get_shipping_date_map()

        risk_locs = set()
        for r in self.risks:
            if r.risk_type in ("OVERWEIGHT", "OVERCOUNT", "WEIGHT_WARNING") and r.location_id:
                risk_locs.add(r.location_id)

        for loc_id, (w, c) in loads.items():
            loc = self.location_map.get(loc_id)
            if not loc:
                continue
            if loc.max_weight > 0 and w / loc.max_weight >= 0.75:
                risk_locs.add(loc_id)
            if loc.max_count > 0 and c / loc.max_count >= 0.75:
                risk_locs.add(loc_id)

        blocked_material_types = set()
        for r in self.risks:
            if r.risk_type == "INBOUND_BLOCKED":
                mt = r.details.get("material_type")
                if mt:
                    blocked_material_types.add(mt)
        if blocked_material_types:
            self._log("info", f"入库受阻的物料类型: {blocked_material_types}")
            for loc in self.locations:
                from models import MaterialType
                allowed_values = [m.value for m in loc.allowed_materials] if loc.allowed_materials else []
                if any(bmt in allowed_values for bmt in blocked_material_types):
                    w, c = loads.get(loc.id, (0.0, 0))
                    if loc.max_weight > 0 and w / loc.max_weight >= 0.5:
                        risk_locs.add(loc.id)

        self._log("info", f"需要腾位/关注的库位: {len(risk_locs)} 个 ({', '.join(sorted(risk_locs))})")

        for risk_loc_id in risk_locs:
            loc = self.location_map.get(risk_loc_id)
            if not loc:
                continue
            w, c = loads.get(risk_loc_id, (0.0, 0))
            target_fill_ratio = 0.65
            weight_excess = max(0.0, w - loc.max_weight * target_fill_ratio)
            count_excess = max(0, c - int(loc.max_count * target_fill_ratio))

            if weight_excess <= 0 and count_excess <= 0:
                weight_excess = min(loc.max_weight * 0.1, w * 0.2)
                count_excess = max(1, int(c * 0.2))

            self._log("info", f"库位 {loc.name}({risk_loc_id}) 需要腾位: "
                              f"腾出约{weight_excess:.1f}t / {count_excess}件 "
                              f"(当前{w:.1f}t/{loc.max_weight:.0f}t, {c}件/{loc.max_count}件)")

            loc_mats = list(mats_by_loc.get(risk_loc_id, []))
            loc_mats.sort(key=lambda m: self._transfer_priority(m, ship_date_map))

            freed_weight = 0.0
            freed_count = 0
            for mat in loc_mats:
                if freed_weight >= weight_excess and freed_count >= count_excess:
                    break

                candidates = self.constraint_engine.find_candidate_locations(
                    mat, loads, mats_by_loc, exclude_locations=[risk_loc_id]
                )

                if not candidates:
                    self._log("warn", f"物料 {mat.id} 未找到可调拨的目标库位")
                    continue

                target_loc, validation = candidates[0]
                priority = self._suggestion_priority(mat, ship_date_map, weight_excess, count_excess)

                self.suggestions.append(TransferSuggestion(
                    material_id=mat.id,
                    from_location=risk_loc_id,
                    to_location=target_loc.id,
                    reason=f"缓解库位 {loc.name} 爆仓风险, 腾位 {mat.weight:.1f}t",
                    priority=priority,
                    expected_benefit={
                        "freed_weight": mat.weight,
                        "freed_count": 1,
                        "target_location": target_loc.name,
                        "warnings": validation.warnings,
                    },
                ))

                w, c = loads.get(risk_loc_id, (0.0, 0))
                loads[risk_loc_id] = (w - mat.weight, c - 1)
                tw, tc = loads.get(target_loc.id, (0.0, 0))
                loads[target_loc.id] = (tw + mat.weight, tc + 1)

                mats_by_loc[risk_loc_id] = [m for m in mats_by_loc[risk_loc_id] if m.id != mat.id]
                mats_by_loc[target_loc.id].append(mat)

                freed_weight += mat.weight
                freed_count += 1

                self._log("info", f"调拨建议: {mat.id}({mat.type.value}, {mat.weight:.1f}t) "
                                  f"{risk_loc_id} -> {target_loc.id}, "
                                  f"已腾位 {freed_weight:.1f}t/{freed_count}件")

        self._add_early_ship_suggestions(loads, mats_by_loc, ship_date_map)
        self.suggestions.sort(key=lambda s: s.priority, reverse=True)

        self._log("info", f"共生成 {len(self.suggestions)} 条调拨建议")
        return self.suggestions

    def _transfer_priority(self, mat: Material, ship_date_map: Dict[str, date]) -> int:
        score = 0

        ship_date = ship_date_map.get(mat.id)
        if ship_date:
            days_to_ship = (ship_date - self.start_date).days
            if days_to_ship <= 3:
                score += 1000
            elif days_to_ship <= 7:
                score += 500
            else:
                score += 100

        if mat.is_offcut or mat.type.value == "余材":
            days_left = mat.days_until_expiry(self.start_date)
            if days_left is not None:
                if days_left <= 3:
                    score += 2000
                elif days_left <= 7:
                    score += 800

        score += int(mat.weight * 10)

        return -score

    def _suggestion_priority(
        self,
        mat: Material,
        ship_date_map: Dict[str, date],
        weight_excess: float,
        count_excess: int,
    ) -> int:
        priority = 50

        ship_date = ship_date_map.get(mat.id)
        if ship_date:
            days_to_ship = (ship_date - self.start_date).days
            if days_to_ship <= 3:
                priority -= 30
            elif days_to_ship <= 7:
                priority -= 10

        if mat.is_offcut or mat.type.value == "余材":
            days_left = mat.days_until_expiry(self.start_date)
            if days_left is not None and days_left <= 3:
                priority += 30

        if mat.weight >= max(10.0, weight_excess * 0.5):
            priority += 20

        return priority

    def _add_early_ship_suggestions(
        self,
        loads: Dict[str, Tuple[float, int]],
        mats_by_loc: Dict[str, List[Material]],
        ship_date_map: Dict[str, date],
    ):
        self._log("info", "检查可提前发货腾位的订单...")

        order_materials: Dict[str, List[Material]] = defaultdict(list)
        for sp in self.shipping_plans:
            for mid in sp.material_ids:
                mat = next((m for m in self.inventory if m.id == mid), None)
                if mat:
                    order_materials[sp.order_id].append(mat)

        high_risk_locs = set()
        for r in self.risks:
            if r.risk_type in ("OVERWEIGHT", "OVERCOUNT") and r.location_id:
                high_risk_locs.add(r.location_id)

        for order_id, mats in order_materials.items():
            if len(mats) < 2:
                continue
            in_risk = sum(1 for m in mats if m.location_id in high_risk_locs)
            if in_risk == 0:
                continue

            total_weight = sum(m.weight for m in mats)
            sp = next((s for s in self.shipping_plans if s.order_id == order_id), None)
            if not sp:
                continue

            days_to_ship = (sp.effective_date - self.start_date).days
            if days_to_ship <= 1:
                continue

            self.suggestions.append(TransferSuggestion(
                material_id="|".join(m.id for m in mats),
                from_location="|".join(sorted(set(m.location_id for m in mats))),
                to_location="SHIP",
                reason=f"订单 {order_id} 可提前发货, 腾位 {total_weight:.1f}t x {len(mats)}件, "
                       f"缓解 {in_risk} 个库位的压力",
                priority=80 + in_risk * 5,
                expected_benefit={
                    "freed_weight": total_weight,
                    "freed_count": len(mats),
                    "order_id": order_id,
                    "original_ship_date": sp.effective_date,
                    "days_advance": days_to_ship,
                },
            ))
            self._log("info", f"提前发货建议: 订单 {order_id} 可提前 {days_to_ship} 天发货, "
                              f"腾位 {total_weight:.1f}t, 涉及 {len(mats)} 件物料")

    def get_suggestions(self) -> List[TransferSuggestion]:
        return self.suggestions
