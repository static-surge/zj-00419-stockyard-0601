from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass

from models import Location, Material, MaterialType
from logger import StockyardLogger


@dataclass
class ValidationResult:
    valid: bool
    errors: List[str]
    warnings: List[str]


class ConstraintEngine:
    def __init__(self, locations: List[Location], logger: Optional[StockyardLogger] = None):
        self.locations = locations
        self.location_map: Dict[str, Location] = {loc.id: loc for loc in locations}
        self.logger = logger

    def _log(self, level: str, msg: str):
        if self.logger:
            if level == "info":
                self.logger.info("CONSTRAINT", msg)
            elif level == "warn":
                self.logger.warn("CONSTRAINT", msg)
            elif level == "error":
                self.logger.error("CONSTRAINT", msg)

    def validate_location_capacity(
        self,
        location_id: str,
        current_weight: float,
        current_count: int,
        add_weight: float = 0.0,
        add_count: int = 0,
    ) -> ValidationResult:
        loc = self.location_map.get(location_id)
        if not loc:
            return ValidationResult(False, [f"库位 {location_id} 不存在"], [])

        errors = []
        warnings = []

        projected_weight = current_weight + add_weight
        projected_count = current_count + add_count

        weight_ratio = projected_weight / loc.max_weight if loc.max_weight > 0 else 0
        count_ratio = projected_count / loc.max_count if loc.max_count > 0 else 0

        if projected_weight > loc.max_weight:
            errors.append(
                f"库位 {loc.name}({location_id}) 超重: 当前{current_weight:.1f}t + 新增{add_weight:.1f}t = "
                f"{projected_weight:.1f}t > 上限{loc.max_weight:.1f}t (超{projected_weight - loc.max_weight:.1f}t)"
            )
        elif weight_ratio >= 0.9:
            warnings.append(
                f"库位 {loc.name}({location_id}) 承重预警: 已用{weight_ratio*100:.1f}% "
                f"({projected_weight:.1f}t/{loc.max_weight:.1f}t)"
            )

        if projected_count > loc.max_count:
            errors.append(
                f"库位 {loc.name}({location_id}) 数量超限: 当前{current_count}件 + 新增{add_count}件 = "
                f"{projected_count}件 > 上限{loc.max_count}件 (超{projected_count - loc.max_count}件)"
            )
        elif count_ratio >= 0.9:
            warnings.append(
                f"库位 {loc.name}({location_id}) 数量预警: 已用{count_ratio*100:.1f}% "
                f"({projected_count}件/{loc.max_count}件)"
            )

        valid = len(errors) == 0
        return ValidationResult(valid, errors, warnings)

    def validate_material_allowed(
        self, location_id: str, material_type: MaterialType, steel_grade: str
    ) -> ValidationResult:
        loc = self.location_map.get(location_id)
        if not loc:
            return ValidationResult(False, [f"库位 {location_id} 不存在"], [])

        errors = []
        warnings = []

        if loc.allowed_materials and material_type not in loc.allowed_materials:
            allowed_names = [m.value for m in loc.allowed_materials]
            errors.append(
                f"库位 {loc.name}({location_id}) 不允许存放 {material_type.value}, "
                f"仅允许: {', '.join(allowed_names)}"
            )

        if loc.preferred_steel_grades and steel_grade not in loc.preferred_steel_grades:
            warnings.append(
                f"库位 {loc.name}({location_id}) 非 {steel_grade} 的优选摆放区, "
                f"优选钢种: {', '.join(loc.preferred_steel_grades)}"
            )

        valid = len(errors) == 0
        return ValidationResult(valid, errors, warnings)

    def validate_crane_accessible(self, location_id: str) -> ValidationResult:
        loc = self.location_map.get(location_id)
        if not loc:
            return ValidationResult(False, [f"库位 {location_id} 不存在"], [])

        errors = []
        if not loc.crane_reachable:
            errors.append(f"库位 {loc.name}({location_id}) 行车不可达, 无法进行调拨作业")

        valid = len(errors) == 0
        return ValidationResult(valid, errors, [])

    def validate_neighbor_grade(
        self,
        location_id: str,
        steel_grade: str,
        location_materials: Dict[str, List[Material]],
    ) -> ValidationResult:
        loc = self.location_map.get(location_id)
        if not loc:
            return ValidationResult(False, [f"库位 {location_id} 不存在"], [])

        warnings = []
        for neighbor_id in loc.neighbor_ids:
            neighbor = self.location_map.get(neighbor_id)
            if not neighbor:
                continue
            mats = location_materials.get(neighbor_id, [])
            if mats:
                neighbor_grades = set(m.steel_grade for m in mats)
                if steel_grade not in neighbor_grades and len(neighbor_grades) > 0:
                    warnings.append(
                        f"库位 {loc.name}({location_id}) 与邻位 {neighbor.name}({neighbor_id}) "
                        f"钢种不同 (新入:{steel_grade}, 邻位:{', '.join(neighbor_grades)}), "
                        f"建议同钢种邻近摆放以便管理"
                    )

        return ValidationResult(True, [], warnings)

    def check_placement_feasibility(
        self,
        material: Material,
        to_location_id: str,
        current_loads: Dict[str, Tuple[float, int]],
        location_materials: Dict[str, List[Material]],
    ) -> ValidationResult:
        all_errors: List[str] = []
        all_warnings: List[str] = []

        r1 = self.validate_crane_accessible(to_location_id)
        all_errors.extend(r1.errors)
        all_warnings.extend(r1.warnings)

        r2 = self.validate_material_allowed(to_location_id, material.type, material.steel_grade)
        all_errors.extend(r2.errors)
        all_warnings.extend(r2.warnings)

        cur_w, cur_c = current_loads.get(to_location_id, (0.0, 0))
        r3 = self.validate_location_capacity(
            to_location_id, cur_w, cur_c, material.weight, 1
        )
        all_errors.extend(r3.errors)
        all_warnings.extend(r3.warnings)

        r4 = self.validate_neighbor_grade(to_location_id, material.steel_grade, location_materials)
        all_warnings.extend(r4.warnings)

        valid = len(all_errors) == 0
        result = ValidationResult(valid, all_errors, all_warnings)

        if self.logger:
            status = "PASS" if valid else "FAIL"
            self._log("info", f"摆放校验 {material.id} -> {to_location_id}: {status}")
            for e in all_errors:
                self._log("error", f"  {e}")
            for w in all_warnings:
                self._log("warn", f"  {w}")

        return result

    def find_candidate_locations(
        self,
        material: Material,
        current_loads: Dict[str, Tuple[float, int]],
        location_materials: Dict[str, List[Material]],
        exclude_locations: Optional[List[str]] = None,
    ) -> List[Tuple[Location, ValidationResult]]:
        exclude = set(exclude_locations or [])
        candidates = []

        for loc in self.locations:
            if loc.id in exclude:
                continue
            result = self.check_placement_feasibility(
                material, loc.id, current_loads, location_materials
            )
            if result.valid:
                candidates.append((loc, result))

        def score(item):
            loc, res = item
            penalty = len(res.warnings) * 10
            w, c = current_loads.get(loc.id, (0.0, 0))
            weight_fill = (w + material.weight) / loc.max_weight
            count_fill = (c + 1) / loc.max_count
            balance_penalty = abs(weight_fill - count_fill) * 5
            grade_match = 0 if material.steel_grade in loc.preferred_steel_grades else 20
            return penalty + balance_penalty + grade_match

        candidates.sort(key=score)
        return candidates
