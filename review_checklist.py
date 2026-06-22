from datetime import date
from typing import List, Dict, Optional, Tuple
from collections import defaultdict

from models import (
    Location, Material, TransferSuggestion, ShippingPlan,
    TransferReview, ReviewItem, ReviewCategory, ReviewActionType
)
from constraints import ConstraintEngine
from logger import StockyardLogger


class ReviewChecklistGenerator:
    def __init__(
        self,
        locations: List[Location],
        inventory: List[Material],
        shipping_plans: List[ShippingPlan],
        constraint_engine: ConstraintEngine,
        start_date: Optional[date] = None,
        logger: Optional[StockyardLogger] = None,
    ):
        self.locations = locations
        self.location_map: Dict[str, Location] = {loc.id: loc for loc in locations}
        self.inventory = inventory
        self.material_map: Dict[str, Material] = {m.id: m for m in inventory}
        self.shipping_plans = shipping_plans
        self.constraint_engine = constraint_engine
        self.start_date = start_date or date.today()
        self.logger = logger
        self.reviews: List[TransferReview] = []

    def _log(self, level: str, msg: str):
        if self.logger:
            if level == "info":
                self.logger.info("REVIEW", msg)
            elif level == "warn":
                self.logger.warn("REVIEW", msg)
            elif level == "error":
                self.logger.error("REVIEW", msg)

    def _get_order_material_map(self) -> Dict[str, List[ShippingPlan]]:
        order_map: Dict[str, List[ShippingPlan]] = defaultdict(list)
        for sp in self.shipping_plans:
            order_map[sp.order_id].append(sp)
        return order_map

    def _review_location(
        self,
        suggestion: TransferSuggestion,
        mat: Optional[Material],
        from_loc: Optional[Location],
        to_loc: Optional[Location],
    ) -> List[ReviewItem]:
        items: List[ReviewItem] = []
        ref = suggestion.material_id

        if not from_loc or not to_loc:
            items.append(ReviewItem(
                category=ReviewCategory.LOCATION,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="库位信息缺失，需人工确认",
                details={"from_location": suggestion.from_location, "to_location": suggestion.to_location},
                notes="源或目标库位不存在，请确认库位编号",
            ))
            return items

        if suggestion.to_location == "SHIP":
            items.append(ReviewItem(
                category=ReviewCategory.LOCATION,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="提前发货出库需确认",
                details={"order_id": suggestion.expected_benefit.get("order_id", ""),
                         "original_ship_date": str(suggestion.expected_benefit.get("original_ship_date", "")),
                         "days_advance": suggestion.expected_benefit.get("days_advance", 0)},
                notes=f"提前 {suggestion.expected_benefit.get('days_advance', 0)} 天发货，需与销售和客户确认",
            ))
            return items

        from_warnings = suggestion.expected_benefit.get("warnings", []) if suggestion.expected_benefit else []

        if from_loc.area != to_loc.area:
            items.append(ReviewItem(
                category=ReviewCategory.LOCATION,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="跨区域调拨需确认",
                details={"from_area": from_loc.area, "to_area": to_loc.area,
                         "from_location": from_loc.name, "to_location": to_loc.name},
                notes=f"从 {from_loc.area} 调往 {to_loc.area}，涉及不同作业区，需确认转运路线和作业安排",
            ))
        else:
            items.append(ReviewItem(
                category=ReviewCategory.LOCATION,
                action_type=ReviewActionType.AUTO_EXEC,
                suggestion_ref=ref,
                title="同区域库位调拨",
                details={"from_area": from_loc.area, "to_area": to_loc.area,
                         "from_location": from_loc.name, "to_location": to_loc.name},
                notes="同区域内调拨，作业路径顺畅",
            ))

        if mat and to_loc.preferred_steel_grades and mat.steel_grade not in to_loc.preferred_steel_grades:
            items.append(ReviewItem(
                category=ReviewCategory.LOCATION,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="目标库位非优选钢种区",
                details={"steel_grade": mat.steel_grade,
                         "preferred_grades": to_loc.preferred_steel_grades,
                         "to_location": to_loc.name},
                notes=f"{mat.steel_grade} 非 {to_loc.name} 的优选钢种，建议确认是否有更合适的库位",
            ))

        if from_warnings:
            for w in from_warnings:
                items.append(ReviewItem(
                    category=ReviewCategory.LOCATION,
                    action_type=ReviewActionType.CONFIRM,
                    suggestion_ref=ref,
                    title="库位约束警告",
                    details={"warning": w},
                    notes="调拨存在约束警告，建议人工复核",
                ))

        return items

    def _review_material(
        self,
        suggestion: TransferSuggestion,
        mat: Optional[Material],
    ) -> List[ReviewItem]:
        items: List[ReviewItem] = []
        ref = suggestion.material_id

        if not mat:
            items.append(ReviewItem(
                category=ReviewCategory.MATERIAL,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="物料信息缺失，需人工确认",
                details={"material_id": suggestion.material_id},
                notes="物料编号不存在或不在库存中，请确认",
            ))
            return items

        if mat.is_offcut or mat.type.value == "余材":
            days_left = mat.days_until_expiry(self.start_date)
            if days_left is not None and days_left <= 3:
                items.append(ReviewItem(
                    category=ReviewCategory.MATERIAL,
                    action_type=ReviewActionType.CONFIRM,
                    suggestion_ref=ref,
                    title="余材即将过期，优先处理",
                    details={"material_id": mat.id, "expiry_date": str(mat.expiry_date),
                             "days_left": days_left, "type": mat.type.value},
                    notes=f"余材 {mat.id} 剩余保质期 {days_left} 天，调拨前建议确认是否应优先投料或报废",
                ))
            else:
                items.append(ReviewItem(
                    category=ReviewCategory.MATERIAL,
                    action_type=ReviewActionType.AUTO_EXEC,
                    suggestion_ref=ref,
                    title="余材常规调拨",
                    details={"material_id": mat.id, "type": mat.type.value,
                             "days_left": days_left if days_left else "无保质期限制"},
                    notes="余材调拨，状态正常",
                ))
        else:
            items.append(ReviewItem(
                category=ReviewCategory.MATERIAL,
                action_type=ReviewActionType.AUTO_EXEC,
                suggestion_ref=ref,
                title="常规物料调拨",
                details={"material_id": mat.id, "type": mat.type.value,
                         "steel_grade": mat.steel_grade, "weight": mat.weight},
                notes=f"{mat.type.value} {mat.steel_grade} {mat.weight:.1f}t，状态正常可调拨",
            ))

        if mat.weight >= 20.0:
            items.append(ReviewItem(
                category=ReviewCategory.MATERIAL,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="超重物料需确认吊具",
                details={"material_id": mat.id, "weight": mat.weight},
                notes=f"物料重 {mat.weight:.1f}t，需确认行车吊具承重和作业人员安排",
            ))

        return items

    def _review_order(
        self,
        suggestion: TransferSuggestion,
        mat: Optional[Material],
    ) -> List[ReviewItem]:
        items: List[ReviewItem] = []
        ref = suggestion.material_id

        if not mat:
            return items

        order_map = self._get_order_material_map()

        if suggestion.to_location == "SHIP":
            order_id = suggestion.expected_benefit.get("order_id", "") if suggestion.expected_benefit else ""
            if order_id:
                days_advance = suggestion.expected_benefit.get("days_advance", 0) if suggestion.expected_benefit else 0
                items.append(ReviewItem(
                    category=ReviewCategory.ORDER,
                    action_type=ReviewActionType.CONFIRM,
                    suggestion_ref=ref,
                    title="订单提前发货需确认",
                    details={"order_id": order_id, "days_advance": days_advance,
                             "original_ship_date": str(suggestion.expected_benefit.get("original_ship_date", ""))},
                    notes=f"订单 {order_id} 提前 {days_advance} 天发货，需确认：1.客户是否同意提前收货 2.车辆运输是否安排 3.出库单据是否齐全",
                ))
            return items

        if mat.order_id:
            ship_plans = order_map.get(mat.order_id, [])
            if ship_plans:
                sp = ship_plans[0]
                days_to_ship = (sp.effective_date - self.start_date).days
                if days_to_ship <= 3:
                    items.append(ReviewItem(
                        category=ReviewCategory.ORDER,
                        action_type=ReviewActionType.CONFIRM,
                        suggestion_ref=ref,
                        title="临近发货物料调拨需确认",
                        details={"order_id": mat.order_id, "ship_date": str(sp.effective_date),
                                 "days_to_ship": days_to_ship, "material_id": mat.id},
                        notes=f"物料 {mat.id} 属于订单 {mat.order_id}，{days_to_ship} 天后即将发货，调拨可能影响出库作业，建议确认",
                    ))
                else:
                    items.append(ReviewItem(
                        category=ReviewCategory.ORDER,
                        action_type=ReviewActionType.AUTO_EXEC,
                        suggestion_ref=ref,
                        title="订单物料常规调拨",
                        details={"order_id": mat.order_id, "ship_date": str(sp.effective_date),
                                 "days_to_ship": days_to_ship},
                        notes=f"距发货还有 {days_to_ship} 天，调拨不影响正常出库",
                    ))
            else:
                items.append(ReviewItem(
                    category=ReviewCategory.ORDER,
                    action_type=ReviewActionType.AUTO_EXEC,
                    suggestion_ref=ref,
                    title="订单物料无对应发货计划",
                    details={"order_id": mat.order_id},
                    notes="订单关联但未找到对应发货计划，可正常调拨",
                ))
        else:
            items.append(ReviewItem(
                category=ReviewCategory.ORDER,
                action_type=ReviewActionType.AUTO_EXEC,
                suggestion_ref=ref,
                title="非订单物料，无发货约束",
                details={"material_id": mat.id},
                notes="物料未关联订单，可自由调拨",
            ))

        return items

    def _review_crane(
        self,
        suggestion: TransferSuggestion,
        from_loc: Optional[Location],
        to_loc: Optional[Location],
    ) -> List[ReviewItem]:
        items: List[ReviewItem] = []
        ref = suggestion.material_id

        if suggestion.to_location == "SHIP":
            items.append(ReviewItem(
                category=ReviewCategory.CRANE,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="发货装车需确认行车和车辆",
                details={"action": "直接发货"},
                notes="需确认装车行车可用性和运输车辆到位时间",
            ))
            return items

        if not from_loc or not to_loc:
            return items

        from_ok = from_loc.crane_reachable
        to_ok = to_loc.crane_reachable

        if not from_ok and not to_ok:
            items.append(ReviewItem(
                category=ReviewCategory.CRANE,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="源库位和目标库位均行车不可达",
                details={"from_location": from_loc.name, "to_location": to_loc.name,
                         "from_crane": from_loc.crane_reachable, "to_crane": to_loc.crane_reachable},
                notes=f"{from_loc.name} 和 {to_loc.name} 均为行车死角，需使用叉车或其他转运设备，请安排",
            ))
        elif not from_ok:
            items.append(ReviewItem(
                category=ReviewCategory.CRANE,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="源库位行车不可达",
                details={"from_location": from_loc.name, "description": from_loc.description},
                notes=f"{from_loc.name} 行车不可达，需先使用叉车转出，请安排",
            ))
        elif not to_ok:
            items.append(ReviewItem(
                category=ReviewCategory.CRANE,
                action_type=ReviewActionType.CONFIRM,
                suggestion_ref=ref,
                title="目标库位行车不可达",
                details={"to_location": to_loc.name, "description": to_loc.description},
                notes=f"{to_loc.name} 行车不可达，需叉车送入，请安排",
            ))
        else:
            items.append(ReviewItem(
                category=ReviewCategory.CRANE,
                action_type=ReviewActionType.AUTO_EXEC,
                suggestion_ref=ref,
                title="行车可达，可正常作业",
                details={"from_location": from_loc.name, "to_location": to_loc.name},
                notes="源库位和目标库位均在行车覆盖范围内，可直接调拨",
            ))

        if from_loc.crane_reachable and to_loc.crane_reachable and from_loc.area == to_loc.area:
            items.append(ReviewItem(
                category=ReviewCategory.CRANE,
                action_type=ReviewActionType.AUTO_EXEC,
                suggestion_ref=ref,
                title="同区域行车作业效率高",
                details={"area": from_loc.area},
                notes="同区域内调拨，预计单车次即可完成",
            ))

        return items

    def generate(self, suggestions: List[TransferSuggestion]) -> List[TransferReview]:
        self.reviews = []
        self._log("info", f"开始生成调拨方案复核清单，共 {len(suggestions)} 条建议...")

        for s in suggestions:
            mat_ids = s.material_id.split("|") if "|" in s.material_id else [s.material_id]
            materials = [self.material_map.get(mid) for mid in mat_ids]
            mat = materials[0] if materials else None

            from_loc_ids = s.from_location.split("|") if "|" in s.from_location else [s.from_location]
            from_loc = self.location_map.get(from_loc_ids[0]) if from_loc_ids else None
            to_loc = None if s.to_location == "SHIP" else self.location_map.get(s.to_location)

            review = TransferReview(
                suggestion=s,
                material=mat,
                from_loc=from_loc,
                to_loc=to_loc,
            )

            review.review_items.extend(self._review_location(s, mat, from_loc, to_loc))
            review.review_items.extend(self._review_material(s, mat))
            review.review_items.extend(self._review_order(s, mat))
            review.review_items.extend(self._review_crane(s, from_loc, to_loc))

            has_confirm = any(item.action_type == ReviewActionType.CONFIRM for item in review.review_items)
            all_auto = all(item.action_type == ReviewActionType.AUTO_EXEC for item in review.review_items)

            review.needs_confirmation = has_confirm
            review.auto_executable = all_auto and len(review.review_items) > 0

            confirm_count = sum(1 for item in review.review_items if item.action_type == ReviewActionType.CONFIRM)
            auto_count = sum(1 for item in review.review_items if item.action_type == ReviewActionType.AUTO_EXEC)

            if s.to_location == "SHIP":
                review.summary = f"提前发货建议（{confirm_count}项需确认）"
            elif review.auto_executable:
                review.summary = f"可直接执行（{auto_count}项复核通过）"
            elif review.needs_confirmation:
                review.summary = f"需仓储确认（{confirm_count}项待确认 / {auto_count}项通过）"
            else:
                review.summary = "状态未知，建议人工复核"

            self.reviews.append(review)

            self._log("info", f"复核: {s.material_id[:20]} | {review.summary}")

        self._log("info", f"复核清单生成完成: {len(self.reviews)} 条, "
                          f"其中 {sum(1 for r in self.reviews if r.auto_executable)} 条可直接执行, "
                          f"{sum(1 for r in self.reviews if r.needs_confirmation)} 条需确认")
        return self.reviews

    def group_by_category(self) -> Dict[ReviewCategory, List[Tuple[TransferReview, List[ReviewItem]]]]:
        grouped: Dict[ReviewCategory, List[Tuple[TransferReview, List[ReviewItem]]]] = defaultdict(list)
        for review in self.reviews:
            items_by_cat: Dict[ReviewCategory, List[ReviewItem]] = defaultdict(list)
            for item in review.review_items:
                items_by_cat[item.category].append(item)
            for cat, items in items_by_cat.items():
                grouped[cat].append((review, items))
        return grouped

    def get_reviews(self) -> List[TransferReview]:
        return self.reviews
