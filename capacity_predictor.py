from datetime import date, timedelta
from typing import List, Dict, Tuple, Optional
from collections import defaultdict

from models import (
    Location, Material, InboundPlan, ShippingPlan,
    DaySnapshot, RiskItem
)
from logger import StockyardLogger


class CapacityPredictor:
    def __init__(
        self,
        locations: List[Location],
        inventory: List[Material],
        inbound_plans: List[InboundPlan],
        shipping_plans: List[ShippingPlan],
        horizon_days: int = 14,
        start_date: Optional[date] = None,
        logger: Optional[StockyardLogger] = None,
    ):
        self.locations = locations
        self.location_map: Dict[str, Location] = {loc.id: loc for loc in locations}
        self.inventory = inventory
        self.inbound_plans = inbound_plans
        self.shipping_plans = shipping_plans
        self.horizon_days = horizon_days
        self.start_date = start_date or date.today()
        self.logger = logger
        self.snapshots: List[DaySnapshot] = []
        self.risks: List[RiskItem] = []

    def _log(self, level: str, msg: str):
        if self.logger:
            if level == "info":
                self.logger.info("CAPACITY", msg)
            elif level == "warn":
                self.logger.warn("CAPACITY", msg)
            elif level == "error":
                self.logger.error("CAPACITY", msg)

    def _group_by_date(self) -> Tuple[Dict[date, List[InboundPlan]], Dict[date, List[ShippingPlan]]]:
        inbound_by_date: Dict[date, List[InboundPlan]] = defaultdict(list)
        for p in self.inbound_plans:
            if self.start_date <= p.planned_date <= self.start_date + timedelta(days=self.horizon_days):
                inbound_by_date[p.planned_date].append(p)

        shipping_by_date: Dict[date, List[ShippingPlan]] = defaultdict(list)
        for p in self.shipping_plans:
            eff_date = p.effective_date
            if self.start_date <= eff_date <= self.start_date + timedelta(days=self.horizon_days):
                shipping_by_date[eff_date].append(p)

        return inbound_by_date, shipping_by_date

    def _get_current_location_loads(self) -> Dict[str, Tuple[float, int]]:
        loads: Dict[str, Tuple[float, int]] = defaultdict(lambda: (0.0, 0))
        for loc in self.locations:
            loads[loc.id] = (0.0, 0)
        for mat in self.inventory:
            w, c = loads.get(mat.location_id, (0.0, 0))
            loads[mat.location_id] = (w + mat.weight, c + 1)
        return loads

    def _get_materials_per_location(
        self, active_materials: List[Material]
    ) -> Dict[str, List[Material]]:
        mats_by_loc: Dict[str, List[Material]] = defaultdict(list)
        for m in active_materials:
            mats_by_loc[m.location_id].append(m)
        return mats_by_loc

    def simulate(self, transfer_shippings: Optional[List[ShippingPlan]] = None) -> List[DaySnapshot]:
        self.snapshots = []
        self.risks = []
        active_materials = list(self.inventory)
        shipped_ids: set = set()

        if transfer_shippings:
            all_shipping = self.shipping_plans + transfer_shippings
        else:
            all_shipping = self.shipping_plans

        inbound_by_date, shipping_by_date = self._group_by_date()
        shipping_by_date = defaultdict(list)
        for p in all_shipping:
            eff_date = p.effective_date
            if self.start_date <= eff_date <= self.start_date + timedelta(days=self.horizon_days):
                shipping_by_date[eff_date].append(p)

        loads = self._get_current_location_loads()

        self._log("info", f"开始库容模拟, 预测周期: {self.horizon_days}天, 起始日期: {self.start_date}")
        self._log("info", f"初始库存: {len(self.inventory)}件, 入库计划: {len(self.inbound_plans)}条, "
                          f"发货计划: {len(all_shipping)}条")

        for day_offset in range(self.horizon_days + 1):
            current_day = self.start_date + timedelta(days=day_offset)
            events: List[str] = []

            todays_shippings = shipping_by_date.get(current_day, [])
            for sp in todays_shippings:
                for mid in sp.material_ids:
                    if mid in shipped_ids:
                        continue
                    mat = next((m for m in active_materials if m.id == mid), None)
                    if mat:
                        w, c = loads.get(mat.location_id, (0.0, 0))
                        loads[mat.location_id] = (max(0.0, w - mat.weight), max(0, c - 1))
                        active_materials = [m for m in active_materials if m.id != mid]
                        shipped_ids.add(mid)
                        events.append(f"发货出库: {mat.id}({mat.type.value}, {mat.weight:.1f}t) 订单:{sp.order_id}")
                        self._log("info", f"[{current_day}] 发货: {mat.id} 从库位 {mat.location_id} 出库, 订单 {sp.order_id}")
                    else:
                        self._log("warn", f"[{current_day}] 发货计划 {sp.id} 中的物料 {mid} 未找到")

            todays_inbounds = inbound_by_date.get(current_day, [])
            for ip in todays_inbounds:
                avg_weight = ip.weight / max(1, ip.count)
                target_loc = self._select_inbound_location(ip, loads, active_materials)
                if target_loc:
                    w, c = loads.get(target_loc, (0.0, 0))
                    loads[target_loc] = (w + ip.weight, c + ip.count)
                    for i in range(ip.count):
                        mat_id = f"{ip.id}_{i+1}"
                        active_materials.append(Material(
                            id=mat_id,
                            type=ip.material_type,
                            steel_grade=ip.steel_grade,
                            weight=avg_weight,
                            location_id=target_loc,
                            inbound_date=current_day,
                        ))
                    events.append(
                        f"入库: {ip.material_type.value} x{ip.count} ({ip.weight:.1f}t) 钢种:{ip.steel_grade} -> {target_loc}"
                    )
                    self._log("info", f"[{current_day}] 入库: {ip.id} {ip.count}件 {ip.weight:.1f}t 到库位 {target_loc}")
                else:
                    events.append(f"入库失败: {ip.material_type.value} x{ip.count} ({ip.weight:.1f}t) 无可用库位!")
                    self._log("error", f"[{current_day}] 入库计划 {ip.id} 无可用库位! 重量:{ip.weight:.1f}t 数量:{ip.count}")
                    self.risks.append(RiskItem(
                        risk_type="INBOUND_BLOCKED",
                        severity="CRITICAL",
                        location_id=None,
                        material_id=ip.id,
                        day=current_day,
                        description=f"入库计划 {ip.id} 无可用库位! {ip.material_type.value} x{ip.count} ({ip.weight:.1f}t) 钢种:{ip.steel_grade}, 来源:{ip.source}",
                        details={
                            "plan_id": ip.id,
                            "material_type": ip.material_type.value,
                            "steel_grade": ip.steel_grade,
                            "weight": ip.weight,
                            "count": ip.count,
                            "source": ip.source,
                        },
                    ))

            loc_loads_snapshot: Dict[str, Tuple[float, int]] = {}
            total_w = 0.0
            total_c = 0
            for loc in self.locations:
                w, c = loads.get(loc.id, (0.0, 0))
                loc_loads_snapshot[loc.id] = (w, c)
                total_w += w
                total_c += c

                if w > loc.max_weight:
                    self.risks.append(RiskItem(
                        risk_type="OVERWEIGHT",
                        severity="HIGH" if (w - loc.max_weight) / loc.max_weight > 0.1 else "MEDIUM",
                        location_id=loc.id,
                        material_id=None,
                        day=current_day,
                        description=f"库位 {loc.name} 超重爆仓: {w:.1f}t > {loc.max_weight:.1f}t (超{w - loc.max_weight:.1f}t)",
                        details={"current_weight": w, "max_weight": loc.max_weight, "excess": w - loc.max_weight},
                    ))
                    self._log("error", f"[{current_day}] 爆仓风险! {loc.name}({loc.id}): {w:.1f}t > {loc.max_weight:.1f}t")
                elif w / loc.max_weight >= 0.9:
                    self.risks.append(RiskItem(
                        risk_type="WEIGHT_WARNING",
                        severity="LOW",
                        location_id=loc.id,
                        material_id=None,
                        day=current_day,
                        description=f"库位 {loc.name} 承重预警: {w:.1f}t / {loc.max_weight:.1f}t ({w/loc.max_weight*100:.1f}%)",
                        details={"current_weight": w, "max_weight": loc.max_weight},
                    ))

                if c > loc.max_count:
                    self.risks.append(RiskItem(
                        risk_type="OVERCOUNT",
                        severity="HIGH" if (c - loc.max_count) / loc.max_count > 0.1 else "MEDIUM",
                        location_id=loc.id,
                        material_id=None,
                        day=current_day,
                        description=f"库位 {loc.name} 数量超限: {c}件 > {loc.max_count}件 (超{c - loc.max_count}件)",
                        details={"current_count": c, "max_count": loc.max_count, "excess": c - loc.max_count},
                    ))
                    self._log("error", f"[{current_day}] 爆仓风险! {loc.name}({loc.id}): {c}件 > {loc.max_count}件")

            snapshot = DaySnapshot(
                day=current_day,
                location_loads=loc_loads_snapshot,
                total_weight=total_w,
                total_count=total_c,
                events=events,
            )
            self.snapshots.append(snapshot)

        self._log("info", f"模拟完成, 共 {len(self.snapshots)} 天快照, 发现 {len(self.risks)} 个风险")
        return self.snapshots

    def _select_inbound_location(
        self,
        ip: InboundPlan,
        loads: Dict[str, Tuple[float, int]],
        active_materials: List[Material],
    ) -> Optional[str]:
        mats_by_loc = self._get_materials_per_location(active_materials)
        candidates = []

        for loc in self.locations:
            if not loc.crane_reachable:
                continue
            if loc.allowed_materials and ip.material_type not in loc.allowed_materials:
                continue
            w, c = loads.get(loc.id, (0.0, 0))
            if w + ip.weight > loc.max_weight:
                continue
            if c + ip.count > loc.max_count:
                continue

            score = 0
            if loc.preferred_steel_grades and ip.steel_grade in loc.preferred_steel_grades:
                score -= 100

            for nid in loc.neighbor_ids:
                neigh_mats = mats_by_loc.get(nid, [])
                if any(m.steel_grade == ip.steel_grade for m in neigh_mats):
                    score -= 50

            fill_ratio = max((w + ip.weight) / loc.max_weight, (c + ip.count) / loc.max_count)
            score += fill_ratio * 30

            if score < 1000:
                candidates.append((score, loc.id))

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[0])
        return candidates[0][1]

    def get_snapshots(self) -> List[DaySnapshot]:
        return self.snapshots

    def get_risks(self) -> List[RiskItem]:
        return self.risks
