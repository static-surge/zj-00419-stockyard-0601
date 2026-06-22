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


class ReviewActionType(Enum):
    CONFIRM = "需仓储人员确认"
    AUTO_EXEC = "可直接执行"


class ReviewCategory(Enum):
    LOCATION = "库位复核"
    MATERIAL = "物料复核"
    ORDER = "订单复核"
    CRANE = "行车可达性复核"


@dataclass
class ReviewItem:
    category: ReviewCategory
    action_type: ReviewActionType
    suggestion_ref: Optional[str]
    title: str
    details: Dict = field(default_factory=dict)
    notes: str = ""


@dataclass
class TransferReview:
    suggestion: TransferSuggestion
    material: Optional[Material]
    from_loc: Optional[Location]
    to_loc: Optional[Location]
    review_items: List[ReviewItem] = field(default_factory=list)
    needs_confirmation: bool = False
    auto_executable: bool = False
    summary: str = ""


@dataclass
class TransferComparison:
    before_snapshots: List[DaySnapshot]
    after_snapshots: List[DaySnapshot]
    released_weight: float
    released_count: int
    before_risks: List[RiskItem]
    after_risks: List[RiskItem]
    before_bottlenecks: List[Bottleneck]
    after_bottlenecks: List[Bottleneck]
    unresolved_bottlenecks: List[Bottleneck] = field(default_factory=list)


@dataclass
class ScenarioResult:
    scenario_id: str
    scenario_name: str
    description: str
    risks: List[RiskItem]
    suggestions: List[TransferSuggestion]
    bottlenecks: List[Bottleneck]
    snapshots: List[DaySnapshot]
    after_snapshots: List[DaySnapshot]
    comparison: Optional[TransferComparison] = None
    key_events: List[str] = field(default_factory=list)


@dataclass
class TransferScenarioCoverage:
    material_id: str
    from_location: str
    to_location: str
    reason: str
    priority: int
    expected_benefit: Dict
    scenario_ids: List[str] = field(default_factory=list)
    is_universal: bool = False


@dataclass
class ScenarioComparisonReport:
    scenarios: List[ScenarioResult]
    universal_suggestions: List[TransferScenarioCoverage]
    scenario_specific_suggestions: Dict[str, List[TransferScenarioCoverage]]
    comprehensive_priority_suggestions: List[TransferScenarioCoverage]
    risk_summary_by_scenario: Dict[str, Dict] = field(default_factory=dict)
    bottleneck_summary_by_scenario: Dict[str, Dict] = field(default_factory=dict)
