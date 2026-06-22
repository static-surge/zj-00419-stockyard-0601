import json
import csv
from datetime import date, datetime
from typing import List, Dict, Any
from pathlib import Path

from models import (
    Location, Material, InboundPlan, ShippingPlan, MaterialType
)


def parse_date(s: str) -> date:
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"无法解析日期格式: {s}")


def parse_material_type(s: str) -> MaterialType:
    mapping = {
        "钢卷": MaterialType.COIL,
        "COIL": MaterialType.COIL,
        "coil": MaterialType.COIL,
        "板坯": MaterialType.SLAB,
        "SLAB": MaterialType.SLAB,
        "slab": MaterialType.SLAB,
        "余材": MaterialType.OFFCUT,
        "OFFCUT": MaterialType.OFFCUT,
        "offcut": MaterialType.OFFCUT,
    }
    if s in mapping:
        return mapping[s]
    raise ValueError(f"未知物料类型: {s}")


def load_locations(file_path: str) -> List[Location]:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"库位配置文件不存在: {file_path}")

    locations: List[Location] = []
    if path.suffix == ".json":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for item in data:
            locations.append(Location(
                id=item["id"],
                name=item["name"],
                area=item["area"],
                max_weight=float(item["max_weight"]),
                max_count=int(item["max_count"]),
                crane_reachable=bool(item.get("crane_reachable", True)),
                allowed_materials=[parse_material_type(m) for m in item.get("allowed_materials", [])],
                neighbor_ids=item.get("neighbor_ids", []),
                preferred_steel_grades=item.get("preferred_steel_grades", []),
                description=item.get("description", ""),
            ))
    elif path.suffix == ".csv":
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                allowed = row.get("allowed_materials", "").split("|") if row.get("allowed_materials") else []
                neighbors = row.get("neighbor_ids", "").split("|") if row.get("neighbor_ids") else []
                preferred = row.get("preferred_steel_grades", "").split("|") if row.get("preferred_steel_grades") else []
                locations.append(Location(
                    id=row["id"],
                    name=row["name"],
                    area=row["area"],
                    max_weight=float(row["max_weight"]),
                    max_count=int(row["max_count"]),
                    crane_reachable=row.get("crane_reachable", "true").lower() == "true",
                    allowed_materials=[parse_material_type(m.strip()) for m in allowed if m.strip()],
                    neighbor_ids=[n.strip() for n in neighbors if n.strip()],
                    preferred_steel_grades=[g.strip() for g in preferred if g.strip()],
                    description=row.get("description", ""),
                ))
    return locations


def load_inventory(file_path: str) -> List[Material]:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"库存文件不存在: {file_path}")

    materials: List[Material] = []
    if path.suffix == ".json":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for item in data:
            shelf_life = item.get("shelf_life_days")
            materials.append(Material(
                id=item["id"],
                type=parse_material_type(item["type"]),
                steel_grade=item["steel_grade"],
                weight=float(item["weight"]),
                location_id=item["location_id"],
                inbound_date=parse_date(item["inbound_date"]),
                shelf_life_days=int(shelf_life) if shelf_life is not None else None,
                order_id=item.get("order_id"),
                is_offcut=bool(item.get("is_offcut", False)),
            ))
    elif path.suffix == ".csv":
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                shelf_life = row.get("shelf_life_days")
                materials.append(Material(
                    id=row["id"],
                    type=parse_material_type(row["type"]),
                    steel_grade=row["steel_grade"],
                    weight=float(row["weight"]),
                    location_id=row["location_id"],
                    inbound_date=parse_date(row["inbound_date"]),
                    shelf_life_days=int(shelf_life) if shelf_life and shelf_life.strip() else None,
                    order_id=row.get("order_id") or None,
                    is_offcut=row.get("is_offcut", "false").lower() == "true",
                ))
    return materials


def load_inbound_plans(file_path: str) -> List[InboundPlan]:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"入库计划文件不存在: {file_path}")

    plans: List[InboundPlan] = []
    if path.suffix == ".json":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for item in data:
            plans.append(InboundPlan(
                id=item["id"],
                material_type=parse_material_type(item["material_type"]),
                steel_grade=item["steel_grade"],
                weight=float(item["weight"]),
                count=int(item["count"]),
                planned_date=parse_date(item["planned_date"]),
                source=item.get("source", ""),
                priority=int(item.get("priority", 0)),
            ))
    elif path.suffix == ".csv":
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                plans.append(InboundPlan(
                    id=row["id"],
                    material_type=parse_material_type(row["material_type"]),
                    steel_grade=row["steel_grade"],
                    weight=float(row["weight"]),
                    count=int(row["count"]),
                    planned_date=parse_date(row["planned_date"]),
                    source=row.get("source", ""),
                    priority=int(row.get("priority", 0)),
                ))
    return plans


def load_shipping_plans(file_path: str) -> List[ShippingPlan]:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"发货计划文件不存在: {file_path}")

    plans: List[ShippingPlan] = []
    if path.suffix == ".json":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for item in data:
            mat_ids = item.get("material_ids", [])
            if isinstance(mat_ids, str):
                mat_ids = [m.strip() for m in mat_ids.split("|") if m.strip()]
            plans.append(ShippingPlan(
                id=item["id"],
                order_id=item["order_id"],
                material_ids=mat_ids,
                planned_date=parse_date(item["planned_date"]),
                destination=item.get("destination", ""),
                priority=int(item.get("priority", 0)),
                delayed=bool(item.get("delayed", False)),
                delay_days=int(item.get("delay_days", 0)),
            ))
    elif path.suffix == ".csv":
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                mat_ids = row.get("material_ids", "").split("|") if row.get("material_ids") else []
                plans.append(ShippingPlan(
                    id=row["id"],
                    order_id=row["order_id"],
                    material_ids=[m.strip() for m in mat_ids if m.strip()],
                    planned_date=parse_date(row["planned_date"]),
                    destination=row.get("destination", ""),
                    priority=int(row.get("priority", 0)),
                    delayed=row.get("delayed", "false").lower() == "true",
                    delay_days=int(row.get("delay_days", 0)),
                ))
    return plans


def load_all_data(data_dir: str) -> Dict[str, Any]:
    data_path = Path(data_dir)
    return {
        "locations": load_locations(str(data_path / "locations.json")),
        "inventory": load_inventory(str(data_path / "inventory.json")),
        "inbound_plans": load_inbound_plans(str(data_path / "inbound_plans.json")),
        "shipping_plans": load_shipping_plans(str(data_path / "shipping_plans.json")),
    }


def load_from_files(
    locations_path: str,
    inventory_path: str,
    inbound_plans_path: str,
    shipping_plans_path: str,
) -> Dict[str, Any]:
    return {
        "locations": load_locations(locations_path),
        "inventory": load_inventory(inventory_path),
        "inbound_plans": load_inbound_plans(inbound_plans_path),
        "shipping_plans": load_shipping_plans(shipping_plans_path),
    }
