from datetime import date, timedelta
from typing import List, Optional

from models import Material, RiskItem
from logger import StockyardLogger


class ShelfLifeMonitor:
    def __init__(
        self,
        inventory: List[Material],
        warning_days: int = 7,
        critical_days: int = 3,
        start_date: Optional[date] = None,
        logger: Optional[StockyardLogger] = None,
    ):
        self.inventory = inventory
        self.warning_days = warning_days
        self.critical_days = critical_days
        self.start_date = start_date or date.today()
        self.logger = logger
        self.risks: List[RiskItem] = []

    def _log(self, level: str, msg: str):
        if self.logger:
            if level == "info":
                self.logger.info("SHELFLIFE", msg)
            elif level == "warn":
                self.logger.warn("SHELFLIFE", msg)
            elif level == "error":
                self.logger.error("SHELFLIFE", msg)

    def check(self, horizon_days: int = 14) -> List[RiskItem]:
        self.risks = []
        self._log("info", f"检查余材保质期, 预警阈值: 临近{self.warning_days}天/紧急{self.critical_days}天")

        offcut_materials = [m for m in self.inventory if m.is_offcut or m.type.value == "余材"]
        self._log("info", f"共发现 {len(offcut_materials)} 件余材")

        for mat in offcut_materials:
            days_left = mat.days_until_expiry(self.start_date)
            if days_left is None:
                self._log("warn", f"余材 {mat.id} 未设置保质期, 跳过检查")
                continue

            expiry_date = mat.expiry_date
            if days_left < 0:
                self.risks.append(RiskItem(
                    risk_type="EXPIRED",
                    severity="CRITICAL",
                    location_id=mat.location_id,
                    material_id=mat.id,
                    day=self.start_date,
                    description=f"余材 {mat.id} 已过期 {-days_left} 天! 到期日: {expiry_date}, 钢种: {mat.steel_grade}, 重量: {mat.weight:.1f}t",
                    details={
                        "material_id": mat.id,
                        "expiry_date": expiry_date,
                        "days_overdue": -days_left,
                        "steel_grade": mat.steel_grade,
                        "weight": mat.weight,
                        "location_id": mat.location_id,
                    },
                ))
                self._log("error", f"余材 {mat.id} 已过期 {-days_left} 天!")

            elif days_left <= self.critical_days:
                self.risks.append(RiskItem(
                    risk_type="EXPIRY_CRITICAL",
                    severity="HIGH",
                    location_id=mat.location_id,
                    material_id=mat.id,
                    day=expiry_date,
                    description=f"余材 {mat.id} 即将过期! 剩余 {days_left} 天, 到期日: {expiry_date}, 钢种: {mat.steel_grade}, 重量: {mat.weight:.1f}t",
                    details={
                        "material_id": mat.id,
                        "expiry_date": expiry_date,
                        "days_left": days_left,
                        "steel_grade": mat.steel_grade,
                        "weight": mat.weight,
                        "location_id": mat.location_id,
                    },
                ))
                self._log("warn", f"余材 {mat.id} 紧急: 仅剩 {days_left} 天保质期")

            elif days_left <= self.warning_days:
                self.risks.append(RiskItem(
                    risk_type="EXPIRY_WARNING",
                    severity="MEDIUM",
                    location_id=mat.location_id,
                    material_id=mat.id,
                    day=expiry_date,
                    description=f"余材 {mat.id} 临近保质期: 剩余 {days_left} 天, 到期日: {expiry_date}, 钢种: {mat.steel_grade}, 重量: {mat.weight:.1f}t",
                    details={
                        "material_id": mat.id,
                        "expiry_date": expiry_date,
                        "days_left": days_left,
                        "steel_grade": mat.steel_grade,
                        "weight": mat.weight,
                        "location_id": mat.location_id,
                    },
                ))
                self._log("info", f"余材 {mat.id} 预警: 剩余 {days_left} 天保质期")

        self.risks.sort(key=lambda r: (
            {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}.get(r.severity, 9),
            (r.details.get("days_left") if r.details.get("days_left") is not None else 999),
        ))

        return self.risks

    def get_expiring_materials(self, within_days: int) -> List[Material]:
        result = []
        for mat in self.inventory:
            if not (mat.is_offcut or mat.type.value == "余材"):
                continue
            days_left = mat.days_until_expiry(self.start_date)
            if days_left is not None and 0 <= days_left <= within_days:
                result.append(mat)
        result.sort(key=lambda m: m.days_until_expiry(self.start_date) or 999)
        return result
