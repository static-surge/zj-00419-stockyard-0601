#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
钢铁库区智能调度与库容预警系统
=================================
功能：
1. 按天推演未来库容，检测爆仓风险
2. 监控余材保质期，识别即将滞留物料
3. 生成库间调拨建议，提前腾位
4. 分析无法调拨解决的瓶颈
5. 输出每天库容变化曲线
6. 生成可复核的运行日志
"""

import os
import sys
import argparse
from datetime import date, datetime
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from models import RiskItem, TransferSuggestion, Bottleneck
from data_loader import load_all_data
from logger import StockyardLogger
from constraints import ConstraintEngine
from capacity_predictor import CapacityPredictor
from shelf_life_monitor import ShelfLifeMonitor
from transfer_engine import TransferEngine
from bottleneck_analyzer import BottleneckAnalyzer
from visualization import ChartRenderer


SCENARIOS = {
    "peak_inbound": "高峰入库场景 - 多批次集中入库导致库容紧张",
    "shipping_delay": "发货延迟场景 - 多单发货延误导致库存积压",
}


def print_header(title: str):
    bar = "=" * 80
    print("\n" + bar)
    print(f"  {title}")
    print(bar)


def print_risks(risks: List[RiskItem]):
    if not risks:
        print("  ✅ 未发现风险")
        return

    severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    risks_sorted = sorted(risks, key=lambda r: (severity_order.get(r.severity, 9), str(r.day)))

    severity_marker = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🔵"}
    risk_type_name = {
        "OVERWEIGHT": "超重爆仓",
        "OVERCOUNT": "数量超限",
        "WEIGHT_WARNING": "承重预警",
        "EXPIRED": "已过期",
        "EXPIRY_CRITICAL": "保质期紧急",
        "EXPIRY_WARNING": "保质期临近",
        "INBOUND_BLOCKED": "入库受阻",
    }

    for r in risks_sorted:
        marker = severity_marker.get(r.severity, "⚪")
        rtype = risk_type_name.get(r.risk_type, r.risk_type)
        day_str = r.day.strftime("%Y-%m-%d") if r.day else "---"
        loc_str = f"库位:{r.location_id}" if r.location_id else ""
        mat_str = f"物料:{r.material_id}" if r.material_id else ""
        print(f"  {marker} [{r.severity:8s}] {day_str} | {rtype:8s} | {loc_str:8s} {mat_str}")
        print(f"        {r.description}")


def print_transfers(suggestions: List[TransferSuggestion]):
    if not suggestions:
        print("  ✅ 无需调拨")
        return

    for i, s in enumerate(suggestions, 1):
        priority_star = "★" * min(5, max(1, s.priority // 20))
        to_str = "🚚 直接发货" if s.to_location == "SHIP" else f"→ 库位 {s.to_location}"
        print(f"  {i:2d}. [{priority_star:5s}] {s.material_id}")
        print(f"      从 {s.from_location} {to_str}")
        print(f"      原因: {s.reason}")
        if s.expected_benefit:
            benefit_parts = []
            if "freed_weight" in s.expected_benefit:
                benefit_parts.append(f"腾位{s.expected_benefit['freed_weight']:.1f}t")
            if "freed_count" in s.expected_benefit:
                benefit_parts.append(f"腾位{s.expected_benefit['freed_count']}件")
            if "days_advance" in s.expected_benefit:
                benefit_parts.append(f"提前{s.expected_benefit['days_advance']}天发货")
            if benefit_parts:
                print(f"      预期收益: {' | '.join(benefit_parts)}")


def print_bottlenecks(bottlenecks: List[Bottleneck]):
    if not bottlenecks:
        print("  ✅ 未发现无法解决的瓶颈 (通过调拨可缓解所有压力)")
        return

    for i, b in enumerate(bottlenecks, 1):
        print(f"  {i}. 库位 {b.location_id} | 起始日 {b.day.strftime('%Y-%m-%d')}")
        print(f"     {b.description}")
        if b.possible_mitigations:
            print(f"     建议措施:")
            for m in b.possible_mitigations:
                print(f"       • {m}")


def run_scenario(scenario_name: str, data_dir: str, horizon_days: int, output_dir: str,
                 today: date, verbose: bool = True):
    os.makedirs(output_dir, exist_ok=True)
    log_file = os.path.join(output_dir, f"{scenario_name}_run.log")

    with StockyardLogger(log_file=log_file, verbose=verbose) as logger:
        logger.section(f"库区智能调度分析 - 场景: {SCENARIOS.get(scenario_name, scenario_name)}")
        logger.info("MAIN", f"分析起始日期: {today}, 预测天数: {horizon_days}")
        logger.info("MAIN", f"数据目录: {data_dir}")
        logger.info("MAIN", f"输出目录: {output_dir}")

        logger.section("步骤1: 加载输入数据")
        data = load_all_data(data_dir)
        locations = data["locations"]
        inventory = data["inventory"]
        inbound_plans = data["inbound_plans"]
        shipping_plans = data["shipping_plans"]

        logger.info("MAIN", f"加载库位: {len(locations)} 个")
        logger.info("MAIN", f"加载库存物料: {len(inventory)} 件")
        logger.info("MAIN", f"加载入库计划: {len(inbound_plans)} 条")
        logger.info("MAIN", f"加载发货计划: {len(shipping_plans)} 条")

        delayed_count = sum(1 for sp in shipping_plans if sp.delayed)
        if delayed_count > 0:
            logger.warn("MAIN", f"检测到 {delayed_count} 条发货计划存在延迟!")

        logger.section("步骤2: 余材保质期检查")
        shelf_monitor = ShelfLifeMonitor(
            inventory=inventory,
            warning_days=7,
            critical_days=3,
            start_date=today,
            logger=logger,
        )
        shelf_risks = shelf_monitor.check(horizon_days=horizon_days)

        logger.section("步骤3: 库容预测模拟")
        constraint_engine = ConstraintEngine(locations=locations, logger=logger)
        predictor = CapacityPredictor(
            locations=locations,
            inventory=inventory,
            inbound_plans=inbound_plans,
            shipping_plans=shipping_plans,
            horizon_days=horizon_days,
            start_date=today,
            logger=logger,
        )
        snapshots = predictor.simulate()
        capacity_risks = predictor.get_risks()

        all_risks = shelf_risks + capacity_risks

        logger.section("步骤4: 生成调拨建议")
        transfer_engine = TransferEngine(
            locations=locations,
            inventory=inventory,
            inbound_plans=inbound_plans,
            shipping_plans=shipping_plans,
            constraint_engine=constraint_engine,
            risks=all_risks,
            start_date=today,
            logger=logger,
        )
        suggestions = transfer_engine.generate_suggestions()

        logger.section("步骤5: 瓶颈分析")
        bottleneck_analyzer = BottleneckAnalyzer(
            locations=locations,
            snapshots=snapshots,
            risks=all_risks,
            logger=logger,
        )
        bottlenecks = bottleneck_analyzer.analyze()

        logger.section("步骤6: 生成库容曲线")
        renderer = ChartRenderer(locations=locations, width=50)
        detail_chart = renderer.render_daily_capacity_chart(snapshots)
        trend_chart = renderer.render_total_curve(snapshots)

        chart_file = os.path.join(output_dir, f"{scenario_name}_capacity_chart.txt")
        with open(chart_file, "w", encoding="utf-8") as f:
            f.write(detail_chart + "\n\n" + trend_chart)
        logger.info("MAIN", f"库容曲线图已保存: {chart_file}")

        # ============ 打印报告 ============
        print_header(f"库区智能调度报告 — {SCENARIOS.get(scenario_name, scenario_name)}")
        print(f"  分析日期: {today}    预测范围: {today} ~ {today + __import__('datetime').timedelta(days=horizon_days)}")
        print(f"  库位总数: {len(locations)}    在库物料: {len(inventory)} 件")
        print(f"  入库计划: {len(inbound_plans)} 条    发货计划: {len(shipping_plans)} 条 (含延迟 {delayed_count} 条)")

        print_header("一、风险清单")
        print_risks(all_risks)

        print_header("二、调拨建议 (按优先级排序)")
        print_transfers(suggestions)

        print_header("三、无法通过调拨解决的瓶颈")
        print_bottlenecks(bottlenecks)

        print_header("四、每天库容变化曲线")
        print(detail_chart)
        print(trend_chart)

        print_header("运行日志")
        print(f"  详细日志已保存至: {log_file}")
        print(f"  库容曲线图已保存至: {chart_file}")
        print()

        return {
            "risks": all_risks,
            "suggestions": suggestions,
            "bottlenecks": bottlenecks,
            "snapshots": snapshots,
            "log_file": log_file,
            "chart_file": chart_file,
        }


def main():
    parser = argparse.ArgumentParser(
        description="钢铁库区智能调度与库容预警系统",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python stockyard.py                          # 运行所有场景
  python stockyard.py -s peak_inbound          # 仅运行高峰入库场景
  python stockyard.py -s shipping_delay -d 10  # 运行发货延迟场景, 预测10天
  python stockyard.py --date 2026-06-21        # 指定分析起始日期
        """,
    )
    parser.add_argument("-s", "--scenario", choices=list(SCENARIOS.keys()) + ["all"],
                        default="all", help="要运行的场景 (默认: all 全部)")
    parser.add_argument("-d", "--days", type=int, default=7,
                        help="预测天数 (默认: 7)")
    parser.add_argument("--date", type=str, default=None,
                        help="分析起始日期 YYYY-MM-DD (默认: 今天)")
    parser.add_argument("--data-dir", type=str, default=None,
                        help="自定义数据目录 (默认使用 sample_data/<场景>)")
    parser.add_argument("-o", "--output-dir", type=str,
                        default=str(ROOT / "output"),
                        help="输出目录 (默认: ./output)")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="静默模式, 不打印详细日志")

    args = parser.parse_args()

    if args.date:
        today = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        today = date(2026, 6, 21)

    verbose = not args.quiet

    scenarios_to_run = list(SCENARIOS.keys()) if args.scenario == "all" else [args.scenario]

    results = {}
    for sn in scenarios_to_run:
        data_dir = args.data_dir or str(ROOT / "sample_data" / sn)
        results[sn] = run_scenario(
            scenario_name=sn,
            data_dir=data_dir,
            horizon_days=args.days,
            output_dir=args.output_dir,
            today=today,
            verbose=verbose,
        )

    print_header("全部场景运行完成")
    for sn, res in results.items():
        print(f"  📦 {SCENARIOS.get(sn, sn)}")
        print(f"     风险: {len(res['risks'])} 项 | 调拨建议: {len(res['suggestions'])} 条 | 瓶颈: {len(res['bottlenecks'])} 个")
        print(f"     日志: {res['log_file']}")
        print(f"     图表: {res['chart_file']}")
    print()


if __name__ == "__main__":
    main()
