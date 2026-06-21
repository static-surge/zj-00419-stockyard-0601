from datetime import date
from typing import List, Dict, Optional
from collections import defaultdict

from models import Location, Bottleneck, RiskItem, DaySnapshot
from logger import StockyardLogger


class BottleneckAnalyzer:
    def __init__(
        self,
        locations: List[Location],
        snapshots: List[DaySnapshot],
        risks: List[RiskItem],
        logger: Optional[StockyardLogger] = None,
    ):
        self.locations = locations
        self.location_map: Dict[str, Location] = {loc.id: loc for loc in locations}
        self.snapshots = snapshots
        self.risks = risks
        self.logger = logger
        self.bottlenecks: List[Bottleneck] = []

    def _log(self, level: str, msg: str):
        if self.logger:
            if level == "info":
                self.logger.info("BOTTLENECK", msg)
            elif level == "warn":
                self.logger.warn("BOTTLENECK", msg)
            elif level == "error":
                self.logger.error("BOTTLENECK", msg)

    def analyze(self) -> List[Bottleneck]:
        self.bottlenecks = []
        self._log("info", "开始分析无法通过调拨解决的瓶颈...")

        loc_risk_days: Dict[str, Dict[date, Dict]] = defaultdict(dict)

        for r in self.risks:
            if r.risk_type not in ("OVERWEIGHT", "OVERCOUNT"):
                continue
            if not r.location_id or not r.day:
                continue
            loc = self.location_map.get(r.location_id)
            if not loc:
                continue

            if r.day not in loc_risk_days[r.location_id]:
                loc_risk_days[r.location_id][r.day] = {"overweight": 0.0, "overcount": 0}

            if r.risk_type == "OVERWEIGHT":
                loc_risk_days[r.location_id][r.day]["overweight"] = max(
                    loc_risk_days[r.location_id][r.day]["overweight"],
                    r.details.get("excess", 0.0),
                )
            elif r.risk_type == "OVERCOUNT":
                loc_risk_days[r.location_id][r.day]["overcount"] = max(
                    loc_risk_days[r.location_id][r.day]["overcount"],
                    r.details.get("excess", 0),
                )

        for loc_id, day_data in loc_risk_days.items():
            loc = self.location_map.get(loc_id)
            if not loc:
                continue

            sorted_days = sorted(day_data.keys())
            consecutive_streaks = []
            current_streak = [sorted_days[0]] if sorted_days else []

            for i in range(1, len(sorted_days)):
                if (sorted_days[i] - sorted_days[i - 1]).days == 1:
                    current_streak.append(sorted_days[i])
                else:
                    if current_streak:
                        consecutive_streaks.append(current_streak)
                    current_streak = [sorted_days[i]]
            if current_streak:
                consecutive_streaks.append(current_streak)

            for streak in consecutive_streaks:
                if len(streak) < 2:
                    continue

                max_ow = max(day_data[d]["overweight"] for d in streak)
                max_oc = max(day_data[d]["overcount"] for d in streak)

                if max_ow / loc.max_weight > 0.15 or max_oc / loc.max_count > 0.15:
                    mitigations = self._suggest_mitigations(loc, max_ow, max_oc)
                    self.bottlenecks.append(Bottleneck(
                        location_id=loc_id,
                        day=streak[0],
                        excess_weight=max_ow,
                        excess_count=max_oc,
                        description=(
                            f"库位 {loc.name}({loc_id}) 持续 {len(streak)} 天爆仓 "
                            f"({streak[0]} ~ {streak[-1]}), 最大超重 {max_ow:.1f}t, "
                            f"最大超 {max_oc} 件"
                        ),
                        possible_mitigations=mitigations,
                    ))
                    self._log("warn", f"瓶颈: {loc.name}({loc_id}) 连续 {len(streak)} 天爆仓, "
                                      f"超重 {max_ow:.1f}t, 超 {max_oc} 件")

        self._log("info", f"分析完成, 发现 {len(self.bottlenecks)} 个无法通过调拨解决的瓶颈")
        return self.bottlenecks

    def _suggest_mitigations(self, loc: Location, excess_w: float, excess_c: int) -> List[str]:
        suggestions = []

        if excess_w > 0:
            suggestions.append(f"紧急扩建或临时堆放区: 需额外承重容量约 {excess_w * 1.2:.1f}t")
        if excess_c > 0:
            suggestions.append(f"增加库位数量或分层堆放: 需额外 {int(excess_c * 1.2)} 个货位")

        if loc.area:
            suggestions.append(f"协调 {loc.area} 周边区域开辟临时通道用于堆放")

        suggestions.append("联系下游工序提前投料消化库存")
        suggestions.append("与销售协调提前发货或直发客户")

        return suggestions

    def get_bottlenecks(self) -> List[Bottleneck]:
        return self.bottlenecks
