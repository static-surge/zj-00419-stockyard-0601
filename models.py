from dataclasses import dataclass, field
from datetime import datetime, date
from enum import Enum
from typing import List, Optional, Dict, Tuple


class MaterialType(Enum):
    COIL = "钢卷"
    SLAB = "板坯"
    OFFCUT = "余材"


@dataclass
class Location:
    id: str
    name: str
    area: str
    max_weight: float
    max_count: int
    crane_reachable: bool
    allowed_materials: List[MaterialType]
    neighbor_ids: List[str] = field(default_factory=list)
    preferred_steel_grades: List[str] = field(default_factory=list)
    description: str = ""


@dataclass
class Material:
    id: str
    type: MaterialType
    steel_grade: str
    weight: float
    location_id: str
    inbound_date: date
    shelf_life_days: Optional[int] = None
    order_id: Optional[str] = None
    is_offcut: bool = False

    @property
    def expiry_date(self) -> Optional[date]:
        if self.shelf_life_days is None:
            return None
        from datetime import timedelta
        return self.inbound_date + timedelta(days=self.shelf_life_days)

    def days_until_expiry(self, today: date) -> Optional[int]:
        if self.expiry_date is None:
            return None
        return (self.expiry_date - today).days


@dataclass
class InboundPlan:
    id: str
    material_type: MaterialType
    steel_grade: str
    weight: float
    count: int
    planned_date: date
    source: str
    priority: int = 0


@dataclass
class ShippingPlan:
    id: str
    order_id: str
    material_ids: List[str]
    planned_date: date
    destination: str
    priority: int = 0
    delayed: bool = False
    delay_days: int = 0

    @property
    def effective_date(self) -> date:
        if self.delayed and self.delay_days > 0:
            from datetime import timedelta
            return self.planned_date + timedelta(days=self.delay_days)
        return self.planned_date


@dataclass
class DaySnapshot:
    day: date
    location_loads: Dict[str, Tuple[float, int]]
    total_weight: float
    total_count: int
    events: List[str] = field(default_factory=list)


@dataclass
class RiskItem:
    risk_type: str
    severity: str
    location_id: Optional[str]
    material_id: Optional[str]
    day: Optional[date]
    description: str
    details: Dict = field(default_factory=dict)


@dataclass
class TransferSuggestion:
    material_id: str
    from_location: str
    to_location: str
    reason: str
    priority: int
    expected_benefit: Dict = field(default_factory=dict)


@dataclass
class Bottleneck:
    location_id: str
    day: date
    excess_weight: float
    excess_count: int
    description: str
    possible_mitigations: List[str] = field(default_factory=list)
