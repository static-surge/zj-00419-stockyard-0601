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

from models import (
    RiskItem, TransferSuggestion, Bottleneck,
    TransferReview, ReviewCategory, ReviewActionType, TransferComparison
)
from data_loader import load_all_data
from logger import StockyardLogger
from constraints import ConstraintEngine
from capacity_predictor import CapacityPredictor
from shelf_life_monitor import ShelfLifeMonitor
from transfer_engine import TransferEngine
from bottleneck_analyzer import BottleneckAnalyzer
from visualization import ChartRenderer
from review_checklist import ReviewChecklistGenerator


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


def print_review_checklist(reviews: List[TransferReview]):
    if not reviews:
        print("  ✅ 无调拨建议，无需复核")
        return

    auto_reviews = [r for r in reviews if r.auto_executable]
    confirm_reviews = [r for r in reviews if r.needs_confirmation]

    print(f"  📋 复核概览: 共 {len(reviews)} 条建议")
    print(f"     ✅ 可直接执行: {len(auto_reviews)} 条")
    print(f"     ⚠️  需仓储确认: {len(confirm_reviews)} 条")
    print()

    if confirm_reviews:
        print("  ⚠️  需仓储人员确认的调拨建议:")
        print("  " + "─" * 75)
        for i, r in enumerate(confirm_reviews, 1):
            s = r.suggestion
            priority_star = "★" * min(5, max(1, s.priority // 20))
            to_str = "🚚 直接发货" if s.to_location == "SHIP" else f"→ 库位 {s.to_location}"
            print(f"  {i:2d}. [{priority_star:5s}] {s.material_id[:30]}")
            print(f"      从 {s.from_location} {to_str}")
            print(f"      状态: 🔴 {r.summary}")
            print(f"      原因: {s.reason}")
            print()
            print(f"      复核项明细:")
            confirm_items = [item for item in r.review_items if item.action_type == ReviewActionType.CONFIRM]
            for j, item in enumerate(confirm_items, 1):
                cat_name = {
                    ReviewCategory.LOCATION: "📍库位",
                    ReviewCategory.MATERIAL: "📦物料",
                    ReviewCategory.ORDER: "📋订单",
                    ReviewCategory.CRANE: "🏗️ 行车",
                }.get(item.category, item.category.value)
                print(f"        {j}. [{cat_name}] {item.title}")
                print(f"           💡 {item.notes}")
            auto_items = [item for item in r.review_items if item.action_type == ReviewActionType.AUTO_EXEC]
            if auto_items:
                print(f"      ✅ 已通过项 ({len(auto_items)}):")
                for item in auto_items:
                    cat_name = {
                        ReviewCategory.LOCATION: "📍",
                        ReviewCategory.MATERIAL: "📦",
                        ReviewCategory.ORDER: "📋",
                        ReviewCategory.CRANE: "🏗️",
                    }.get(item.category, "")
                    print(f"         {cat_name} {item.title}")
            print()

    if auto_reviews:
        print("  ✅ 可直接执行的调拨建议:")
        print("  " + "─" * 75)
        for i, r in enumerate(auto_reviews, 1):
            s = r.suggestion
            priority_star = "★" * min(5, max(1, s.priority // 20))
            to_str = "🚚 直接发货" if s.to_location == "SHIP" else f"→ 库位 {s.to_location}"
            print(f"  {i:2d}. [{priority_star:5s}] {s.material_id[:30]}")
            print(f"      从 {s.from_location} {to_str}")
            print(f"      状态: 🟢 {r.summary}")
            print(f"      原因: {s.reason}")
            if s.expected_benefit:
                benefit_parts = []
                if "freed_weight" in s.expected_benefit:
                    benefit_parts.append(f"腾位{s.expected_benefit['freed_weight']:.1f}t")
                if "freed_count" in s.expected_benefit:
                    benefit_parts.append(f"腾位{s.expected_benefit['freed_count']}件")
                if benefit_parts:
                    print(f"      预期收益: {' | '.join(benefit_parts)}")
            print()

    print("  📊 按复核维度统计:")
    print("  " + "─" * 75)
    stats = {}
    for r in reviews:
        for item in r.review_items:
            cat = item.category
            if cat not in stats:
                stats[cat] = {"confirm": 0, "auto": 0}
            if item.action_type == ReviewActionType.CONFIRM:
                stats[cat]["confirm"] += 1
            else:
                stats[cat]["auto"] += 1

    cat_labels = {
        ReviewCategory.LOCATION: "📍 库位复核",
        ReviewCategory.MATERIAL: "📦 物料复核",
        ReviewCategory.ORDER: "📋 订单复核",
        ReviewCategory.CRANE: "🏗️ 行车可达性复核",
    }
    for cat, counts in stats.items():
        label = cat_labels.get(cat, cat.value)
        total = counts["confirm"] + counts["auto"]
        print(f"    {label}: 共{total:2d}项 | 需确认 {counts['confirm']:2d}项 | 通过 {counts['auto']:2d}项")
    print()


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

        logger.section("步骤3: 库容预测模拟（调拨前）")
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
        before_snapshots = predictor.simulate()
        before_capacity_risks = predictor.get_risks()

        all_risks = shelf_risks + before_capacity_risks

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

        logger.section("步骤5: 调拨方案复核清单生成")
        review_generator = ReviewChecklistGenerator(
            locations=locations,
            inventory=inventory,
            shipping_plans=shipping_plans,
            constraint_engine=constraint_engine,
            start_date=today,
            logger=logger,
        )
        reviews = review_generator.generate(suggestions)

        logger.section("步骤6: 调拨后模拟与瓶颈对比")
        after_snapshots, after_risks, released_weight, released_count = predictor.simulate_with_transfers(suggestions)

        before_bottleneck_analyzer = BottleneckAnalyzer(
            locations=locations,
            snapshots=before_snapshots,
            risks=all_risks,
            logger=logger,
        )
        before_bottlenecks = before_bottleneck_analyzer.analyze()

        after_all_risks = shelf_risks + after_risks
        after_bottleneck_analyzer = BottleneckAnalyzer(
            locations=locations,
            snapshots=after_snapshots,
            risks=after_all_risks,
            logger=logger,
        )
        after_bottlenecks = after_bottleneck_analyzer.analyze()

        before_bn_keys = {(b.location_id, str(b.day)) for b in before_bottlenecks}
        after_bn_keys = {(b.location_id, str(b.day)) for b in after_bottlenecks}
        unresolved_keys = before_bn_keys & after_bn_keys
        unresolved_bottlenecks = [b for b in after_bottlenecks if (b.location_id, str(b.day)) in unresolved_keys]

        comparison = TransferComparison(
            before_snapshots=before_snapshots,
            after_snapshots=after_snapshots,
            released_weight=released_weight,
            released_count=released_count,
            before_risks=all_risks,
            after_risks=after_all_risks,
            before_bottlenecks=before_bottlenecks,
            after_bottlenecks=after_bottlenecks,
            unresolved_bottlenecks=unresolved_bottlenecks,
        )

        logger.section("步骤7: 生成库容曲线与对比报告")
        renderer = ChartRenderer(locations=locations, width=50)
        detail_chart = renderer.render_daily_capacity_chart(before_snapshots)
        trend_chart = renderer.render_total_curve(before_snapshots)
        team_report = renderer.render_team_meeting_report(comparison)

        chart_file = os.path.join(output_dir, f"{scenario_name}_capacity_chart.txt")
        report_file = os.path.join(output_dir, f"{scenario_name}_team_meeting_report.txt")
        with open(chart_file, "w", encoding="utf-8") as f:
            f.write(detail_chart + "\n\n" + trend_chart)
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(team_report)
        logger.info("MAIN", f"库容曲线图已保存: {chart_file}")
        logger.info("MAIN", f"班组会议报告已保存: {report_file}")

        # ============ 打印报告 ============
        print_header(f"库区智能调度报告 — {SCENARIOS.get(scenario_name, scenario_name)}")
        print(f"  分析日期: {today}    预测范围: {today} ~ {today + __import__('datetime').timedelta(days=horizon_days)}")
        print(f"  库位总数: {len(locations)}    在库物料: {len(inventory)} 件")
        print(f"  入库计划: {len(inbound_plans)} 条    发货计划: {len(shipping_plans)} 条 (含延迟 {delayed_count} 条)")

        print_header("一、风险清单")
        print_risks(all_risks)

        print_header("二、调拨建议 (按优先级排序)")
        print_transfers(suggestions)

        print_header("三、调拨方案复核清单")
        print_review_checklist(reviews)

        print_header("四、班组会议报告（调拨前后对比 + 释放吨位 + 未解决瓶颈）")
        print(team_report)

        print_header("五、调拨前每天库容变化曲线")
        print(detail_chart)
        print(trend_chart)

        print_header("运行日志与输出文件")
        print(f"  详细日志已保存至: {log_file}")
        print(f"  库容曲线图已保存至: {chart_file}")
        print(f"  班组会议报告已保存至: {report_file}")
        print()

        return {
            "risks": all_risks,
            "suggestions": suggestions,
            "reviews": reviews,
            "bottlenecks": after_bottlenecks,
            "unresolved_bottlenecks": unresolved_bottlenecks,
            "snapshots": before_snapshots,
            "after_snapshots": after_snapshots,
            "comparison": comparison,
            "log_file": log_file,
            "chart_file": chart_file,
            "report_file": report_file,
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
        review_count = len(res.get("reviews", []))
        auto_count = sum(1 for r in res.get("reviews", []) if r.auto_executable)
        confirm_count = sum(1 for r in res.get("reviews", []) if r.needs_confirmation)
        unresolved = len(res.get("unresolved_bottlenecks", []))
        print(f"     风险: {len(res['risks'])} 项 | 调拨建议: {len(res['suggestions'])} 条 | "
              f"可直接执行: {auto_count} 条 | 需确认: {confirm_count} 条")
        print(f"     调拨后瓶颈: {len(res['bottlenecks'])} 个 | 仍未解决: {unresolved} 个")
        print(f"     日志: {res['log_file']}")
        print(f"     库容曲线: {res['chart_file']}")
        print(f"     班组会议报告: {res['report_file']}")
    print()


if __name__ == "__main__":
    main()
