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
    TransferReview, ReviewCategory, ReviewActionType, TransferComparison,
    ScenarioComparisonReport, ScenarioResult, TransferScenarioCoverage,
)
from data_loader import load_all_data, load_from_files
from logger import StockyardLogger
from constraints import ConstraintEngine
from capacity_predictor import CapacityPredictor
from shelf_life_monitor import ShelfLifeMonitor
from transfer_engine import TransferEngine
from bottleneck_analyzer import BottleneckAnalyzer
from visualization import ChartRenderer
from review_checklist import ReviewChecklistGenerator
from scenario_engine import ScenarioEngine


SCENARIOS = {
    "peak_inbound": "高峰入库场景 - 多批次集中入库导致库容紧张",
    "shipping_delay": "发货延迟场景 - 多单发货延误导致库存积压",
    "multi_scenario": "多日情景对比 - 同一库存叠加三种情景推演并综合对比",
}


def _generate_run_name(run_label: str = None) -> str:
    if run_label:
        return run_label
    return datetime.now().strftime("%Y%m%d_%H%M%S")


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


def run_analysis(
    run_name: str,
    locations,
    inventory,
    inbound_plans,
    shipping_plans,
    horizon_days: int,
    output_dir: str,
    today: date,
    verbose: bool = True,
):
    os.makedirs(output_dir, exist_ok=True)
    log_file = os.path.join(output_dir, f"{run_name}_run.log")

    with StockyardLogger(log_file=log_file, verbose=verbose) as logger:
        logger.section(f"库区智能调度分析 — {run_name}")
        logger.info("MAIN", f"分析起始日期: {today}, 预测天数: {horizon_days}")
        logger.info("MAIN", f"输出目录: {output_dir}")

        logger.section("步骤1: 校验输入数据")
        logger.info("MAIN", f"加载库位: {len(locations)} 个")
        logger.info("MAIN", f"加载库存物料: {len(inventory)} 件")
        logger.info("MAIN", f"加载入库计划: {len(inbound_plans)} 条")
        logger.info("MAIN", f"加载发货计划: {len(shipping_plans)} 条")

        if not locations:
            logger.error("MAIN", "库位数据为空，无法继续分析")
            print("❌ 错误: 库位数据为空，请检查 --locations 参数")
            return None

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

        chart_file = os.path.join(output_dir, f"{run_name}_capacity_chart.txt")
        report_file = os.path.join(output_dir, f"{run_name}_team_meeting_report.txt")
        risks_file = os.path.join(output_dir, f"{run_name}_risk_list.txt")
        transfers_file = os.path.join(output_dir, f"{run_name}_transfer_suggestions.txt")
        bottleneck_file = os.path.join(output_dir, f"{run_name}_bottleneck_analysis.txt")

        with open(chart_file, "w", encoding="utf-8") as f:
            f.write(detail_chart + "\n\n" + trend_chart)
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(team_report)
        with open(risks_file, "w", encoding="utf-8") as f:
            _write_risks_text(f, all_risks)
        with open(transfers_file, "w", encoding="utf-8") as f:
            _write_transfers_text(f, suggestions)
        with open(bottleneck_file, "w", encoding="utf-8") as f:
            _write_bottlenecks_text(f, after_bottlenecks, unresolved_bottlenecks)

        logger.info("MAIN", f"风险清单已保存: {risks_file}")
        logger.info("MAIN", f"调拨建议已保存: {transfers_file}")
        logger.info("MAIN", f"瓶颈分析已保存: {bottleneck_file}")
        logger.info("MAIN", f"库容曲线图已保存: {chart_file}")
        logger.info("MAIN", f"班组会议报告已保存: {report_file}")

        print_header(f"库区智能调度报告 — {run_name}")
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
        print(f"  风险清单:      {risks_file}")
        print(f"  调拨建议:      {transfers_file}")
        print(f"  瓶颈分析:      {bottleneck_file}")
        print(f"  库容曲线图:    {chart_file}")
        print(f"  班组会议报告:  {report_file}")
        print(f"  详细日志:      {log_file}")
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
            "risks_file": risks_file,
            "transfers_file": transfers_file,
            "bottleneck_file": bottleneck_file,
        }


def _write_risks_text(f, risks: List[RiskItem]):
    severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    risks_sorted = sorted(risks, key=lambda r: (severity_order.get(r.severity, 9), str(r.day)))
    risk_type_name = {
        "OVERWEIGHT": "超重爆仓",
        "OVERCOUNT": "数量超限",
        "WEIGHT_WARNING": "承重预警",
        "EXPIRED": "已过期",
        "EXPIRY_CRITICAL": "保质期紧急",
        "EXPIRY_WARNING": "保质期临近",
        "INBOUND_BLOCKED": "入库受阻",
    }
    f.write(f"风险清单 (共 {len(risks)} 项)\n")
    f.write("=" * 80 + "\n")
    if not risks:
        f.write("未发现风险\n")
        return
    for i, r in enumerate(risks_sorted, 1):
        rtype = risk_type_name.get(r.risk_type, r.risk_type)
        day_str = r.day.strftime("%Y-%m-%d") if r.day else "---"
        loc_str = f"库位:{r.location_id}" if r.location_id else ""
        mat_str = f"物料:{r.material_id}" if r.material_id else ""
        f.write(f"{i}. [{r.severity}] {day_str} | {rtype} | {loc_str} {mat_str}\n")
        f.write(f"   {r.description}\n")


def _write_transfers_text(f, suggestions: List[TransferSuggestion]):
    f.write(f"调拨建议 (共 {len(suggestions)} 条)\n")
    f.write("=" * 80 + "\n")
    if not suggestions:
        f.write("无需调拨\n")
        return
    for i, s in enumerate(suggestions, 1):
        to_str = "直接发货" if s.to_location == "SHIP" else f"-> 库位 {s.to_location}"
        f.write(f"{i}. [{s.priority}] {s.material_id}\n")
        f.write(f"   从 {s.from_location} {to_str}\n")
        f.write(f"   原因: {s.reason}\n")
        if s.expected_benefit:
            benefit_parts = []
            if "freed_weight" in s.expected_benefit:
                benefit_parts.append(f"腾位{s.expected_benefit['freed_weight']:.1f}t")
            if "freed_count" in s.expected_benefit:
                benefit_parts.append(f"腾位{s.expected_benefit['freed_count']}件")
            if "days_advance" in s.expected_benefit:
                benefit_parts.append(f"提前{s.expected_benefit['days_advance']}天发货")
            if benefit_parts:
                f.write(f"   预期收益: {' | '.join(benefit_parts)}\n")


def _write_bottlenecks_text(f, bottlenecks: List[Bottleneck], unresolved: List[Bottleneck]):
    f.write(f"瓶颈分析\n")
    f.write("=" * 80 + "\n")
    f.write(f"调拨后瓶颈: {len(bottlenecks)} 个 | 仍未解决: {len(unresolved)} 个\n\n")
    if not unresolved:
        f.write("调拨后所有瓶颈均已缓解或消除\n")
    else:
        f.write("仍未解决的瓶颈:\n")
        for i, b in enumerate(unresolved, 1):
            f.write(f"{i}. 库位 {b.location_id} | 起始日 {b.day.strftime('%Y-%m-%d')}\n")
            f.write(f"   {b.description}\n")
            if b.possible_mitigations:
                f.write(f"   建议措施:\n")
                for m in b.possible_mitigations:
                    f.write(f"     - {m}\n")


def run_multi_scenario_analysis(
    run_name: str,
    locations,
    inventory,
    inbound_plans,
    shipping_plans,
    horizon_days: int,
    output_dir: str,
    today: date,
    verbose: bool = True,
):
    os.makedirs(output_dir, exist_ok=True)
    log_file = os.path.join(output_dir, f"{run_name}_run.log")

    with StockyardLogger(log_file=log_file, verbose=verbose) as logger:
        logger.section(f"多日情景对比分析 — {run_name}")
        logger.info("MAIN", f"分析起始日期: {today}, 预测天数: {horizon_days}")
        logger.info("MAIN", f"输出目录: {output_dir}")
        logger.info("MAIN", f"基础数据: 库位{len(locations)}个, 库存{len(inventory)}件, "
                              f"入库计划{len(inbound_plans)}条, 发货计划{len(shipping_plans)}条")

        logger.section("步骤1: 初始化情景引擎")
        engine = ScenarioEngine(
            locations=locations,
            inventory=inventory,
            inbound_plans=inbound_plans,
            shipping_plans=shipping_plans,
            horizon_days=horizon_days,
            start_date=today,
            logger=logger,
        )

        logger.section("步骤2: 依次推演三种情景")
        report = engine.run_all_scenarios()

        logger.section("步骤3: 生成多情景对比报告")
        renderer = ChartRenderer(locations=locations, width=60)
        comparison_report_text = renderer.render_scenario_comparison_report(report)

        comparison_file = os.path.join(output_dir, f"{run_name}_scenario_comparison.txt")
        events_file = os.path.join(output_dir, f"{run_name}_scenario_events.txt")

        with open(comparison_file, "w", encoding="utf-8") as f:
            f.write(comparison_report_text)

        with open(events_file, "w", encoding="utf-8") as f:
            f.write(_build_scenario_events_text(report))

        logger.info("MAIN", f"多情景对比报告已保存: {comparison_file}")
        logger.info("MAIN", f"情景事件日志已保存: {events_file}")

        for sr in report.scenarios:
            scenario_risks_file = os.path.join(output_dir, f"{run_name}_{sr.scenario_id}_risk_list.txt")
            scenario_transfers_file = os.path.join(output_dir, f"{run_name}_{sr.scenario_id}_transfer_suggestions.txt")
            scenario_bottleneck_file = os.path.join(output_dir, f"{run_name}_{sr.scenario_id}_bottleneck_analysis.txt")

            with open(scenario_risks_file, "w", encoding="utf-8") as f:
                _write_risks_text(f, sr.risks)
            with open(scenario_transfers_file, "w", encoding="utf-8") as f:
                _write_transfers_text(f, sr.suggestions)
            with open(scenario_bottleneck_file, "w", encoding="utf-8") as f:
                _write_bottlenecks_text(
                    f,
                    sr.bottlenecks,
                    sr.comparison.unresolved_bottlenecks if sr.comparison else [],
                )

            logger.info("MAIN", f"情景 {sr.scenario_name}: 风险{len(sr.risks)}项, "
                                  f"调拨{len(sr.suggestions)}条, "
                                  f"瓶颈{len(sr.bottlenecks)}个")

        print_header(f"多日情景对比报告 — {run_name}")
        print(f"  分析日期: {today}    预测范围: {today} ~ {today + __import__('datetime').timedelta(days=horizon_days)}")
        print(f"  库位总数: {len(locations)}    在库物料: {len(inventory)} 件")
        print(f"  对比情景: 高峰入库 / 发货延迟 / 余材集中到期")

        print_header("一、多情景风险对比总览")
        for sr in report.scenarios:
            summary = report.risk_summary_by_scenario.get(sr.scenario_id, {})
            print(f"  {sr.scenario_name}: 风险{summary.get('total', 0)}项 "
                  f"(CRITICAL:{summary.get('by_severity', {}).get('CRITICAL', 0)} "
                  f"HIGH:{summary.get('by_severity', {}).get('HIGH', 0)} "
                  f"MEDIUM:{summary.get('by_severity', {}).get('MEDIUM', 0)} "
                  f"LOW:{summary.get('by_severity', {}).get('LOW', 0)})")

        print_header("二、通用调拨建议（全部情景有效）")
        if report.universal_suggestions:
            for i, cov in enumerate(report.universal_suggestions, 1):
                to_str = "🚚 直接发货" if cov.to_location == "SHIP" else f"→ 库位 {cov.to_location}"
                print(f"  {i}. [{cov.priority:3d}] {cov.material_id}")
                print(f"      从 {cov.from_location} {to_str}")
                print(f"      原因: {cov.reason}")
                scenario_names = [s.scenario_name for s in report.scenarios if s.scenario_id in cov.scenario_ids]
                print(f"      ✅ 通用情景: {', '.join(scenario_names)}")
        else:
            print("  无通用调拨建议")

        print_header("三、情景特定调拨建议")
        has_specific = False
        for sr in report.scenarios:
            items = report.scenario_specific_suggestions.get(sr.scenario_id, [])
            if not items:
                continue
            has_specific = True
            print(f"  ── 仅在「{sr.scenario_name}」情景下有效 ({len(items)} 条) ──")
            for i, cov in enumerate(items, 1):
                to_str = "🚚 直接发货" if cov.to_location == "SHIP" else f"→ 库位 {cov.to_location}"
                print(f"  {i}. [{cov.priority:3d}] {cov.material_id}")
                print(f"      从 {cov.from_location} {to_str}")
                scenario_names = [s.scenario_name for s in report.scenarios if s.scenario_id in cov.scenario_ids]
                print(f"      🎯 适用情景: {', '.join(scenario_names)}")
        if not has_specific:
            print("  所有调拨建议均为通用建议")

        print_header("四、综合优先级排序")
        if report.comprehensive_priority_suggestions:
            print(f"  {'#':>3}  {'优先级':>6}  {'物料':<20}  {'覆盖':>6}  {'类型':<6}")
            print("  " + "─" * 60)
            for i, cov in enumerate(report.comprehensive_priority_suggestions, 1):
                coverage = f"{len(cov.scenario_ids)}/{len(report.scenarios)}"
                stype = "通用" if cov.is_universal else "特定"
                mat_short = cov.material_id[:20]
                print(f"  {i:>3}  {cov.priority:>6}  {mat_short:<20}  {coverage:>6}  {stype:<6}")
        else:
            print("  无调拨建议")

        print_header("五、详细对比报告")
        print(comparison_report_text)

        print_header("输出文件")
        print(f"  多情景对比报告:  {comparison_file}")
        print(f"  情景事件日志:    {events_file}")
        for sr in report.scenarios:
            print(f"  [{sr.scenario_name}]")
            print(f"    风险清单: {os.path.join(output_dir, f'{run_name}_{sr.scenario_id}_risk_list.txt')}")
            print(f"    调拨建议: {os.path.join(output_dir, f'{run_name}_{sr.scenario_id}_transfer_suggestions.txt')}")
            print(f"    瓶颈分析: {os.path.join(output_dir, f'{run_name}_{sr.scenario_id}_bottleneck_analysis.txt')}")
        print(f"  详细日志:        {log_file}")
        print()

        return {
            "report": report,
            "comparison_file": comparison_file,
            "events_file": events_file,
            "log_file": log_file,
        }


def _build_scenario_events_text(report: ScenarioComparisonReport) -> str:
    lines = []
    lines.append("多情景关键事件日志")
    lines.append("=" * 80)
    for sr in report.scenarios:
        lines.append("")
        lines.append(f"情景: {sr.scenario_name}")
        lines.append(f"描述: {sr.description}")
        lines.append("-" * 80)
        if not sr.key_events:
            lines.append("无关键事件")
        else:
            for evt in sr.key_events:
                lines.append(f"  {evt}")
    lines.append("")
    lines.append("=" * 80)
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="钢铁库区智能调度与库容预警系统",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用方式一 — 指定各数据文件:
  python stockyard.py --locations loc.json --inventory inv.json --inbound inb.json --shipping shp.json
  python stockyard.py -l loc.json -i inv.json -ib inb.json -sh shp.json -d 10 -o ./output

使用方式二 — 使用内置样例场景:
  python stockyard.py -s peak_inbound
  python stockyard.py -s shipping_delay -d 10
  python stockyard.py -s multi_scenario -d 7
  python stockyard.py -s all

数据文件格式: 支持 .json 和 .csv
  --locations   库位容量配置 (id, name, area, max_weight, max_count, ...)
  --inventory   当前库存明细 (id, type, steel_grade, weight, location_id, ...)
  --inbound     预计入库计划 (id, material_type, steel_grade, weight, count, planned_date, ...)
  --shipping    发货计划     (id, order_id, material_ids, planned_date, destination, ...)

输出文件 (均生成在 --output 目录下):
  <run_name>_risk_list.txt            风险清单
  <run_name>_transfer_suggestions.txt 调拨建议
  <run_name>_bottleneck_analysis.txt  瓶颈分析
  <run_name>_capacity_chart.txt       库容曲线
  <run_name>_team_meeting_report.txt  班组会议报告
  <run_name>_run.log                  运行日志
        """,
    )

    data_group = parser.add_argument_group("数据输入 (指定文件路径)")
    data_group.add_argument("-l", "--locations", type=str, default=None,
                            help="库位容量配置文件路径 (.json/.csv)")
    data_group.add_argument("-i", "--inventory", type=str, default=None,
                            help="当前库存文件路径 (.json/.csv)")
    data_group.add_argument("-ib", "--inbound", type=str, default=None,
                            help="预计入库计划文件路径 (.json/.csv)")
    data_group.add_argument("-sh", "--shipping", type=str, default=None,
                            help="发货计划文件路径 (.json/.csv)")

    scenario_group = parser.add_argument_group("样例场景 (便捷方式, 无需指定文件)")
    scenario_group.add_argument("-s", "--scenario", choices=list(SCENARIOS.keys()) + ["all"],
                                default=None, help="运行内置样例场景")

    parser.add_argument("-d", "--days", type=int, default=7,
                        help="预测天数 (默认: 7)")
    parser.add_argument("--date", type=str, default=None,
                        help="分析起始日期 YYYY-MM-DD (默认: 今天)")
    parser.add_argument("-o", "--output", type=str,
                        default=str(ROOT / "output"),
                        help="输出目录 (默认: ./output)")
    parser.add_argument("--name", type=str, default=None,
                        help="本次运行名称 (默认: 场景名 或 时间戳)")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="静默模式, 不打印详细日志")

    args = parser.parse_args()

    if args.date:
        today = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        today = date.today()

    verbose = not args.quiet

    has_explicit_files = any([args.locations, args.inventory, args.inbound, args.shipping])

    if has_explicit_files:
        missing = []
        if not args.locations:
            missing.append("--locations")
        if not args.inventory:
            missing.append("--inventory")
        if not args.inbound:
            missing.append("--inbound")
        if not args.shipping:
            missing.append("--shipping")
        if missing:
            parser.error(f"指定了部分数据文件但缺少: {', '.join(missing)}。"
                         f"请同时提供 --locations, --inventory, --inbound, --shipping 四个文件，"
                         f"或使用 -s 指定样例场景。")

        run_name = args.name or _generate_run_name()
        data = load_from_files(args.locations, args.inventory, args.inbound, args.shipping)

        result = run_analysis(
            run_name=run_name,
            locations=data["locations"],
            inventory=data["inventory"],
            inbound_plans=data["inbound_plans"],
            shipping_plans=data["shipping_plans"],
            horizon_days=args.days,
            output_dir=args.output,
            today=today,
            verbose=verbose,
        )

        if result:
            _print_run_summary(run_name, result)

    elif args.scenario:
        if args.scenario == "multi_scenario":
            run_name = args.name or "multi_scenario"
            data_dir = str(ROOT / "sample_data" / "multi_scenario")
            data = load_all_data(data_dir)

            result = run_multi_scenario_analysis(
                run_name=run_name,
                locations=data["locations"],
                inventory=data["inventory"],
                inbound_plans=data["inbound_plans"],
                shipping_plans=data["shipping_plans"],
                horizon_days=args.days,
                output_dir=args.output,
                today=today,
                verbose=verbose,
            )
        else:
            scenarios_to_run = list(SCENARIOS.keys()) if args.scenario == "all" else [args.scenario]
            scenarios_to_run = [s for s in scenarios_to_run if s != "multi_scenario"]

            results = {}
            for sn in scenarios_to_run:
                run_name = args.name or sn
                data_dir = str(ROOT / "sample_data" / sn)
                data = load_all_data(data_dir)

                results[sn] = run_analysis(
                    run_name=run_name,
                    locations=data["locations"],
                    inventory=data["inventory"],
                    inbound_plans=data["inbound_plans"],
                    shipping_plans=data["shipping_plans"],
                    horizon_days=args.days,
                    output_dir=args.output,
                    today=today,
                    verbose=verbose,
                )

            if results:
                print_header("全部场景运行完成")
                for sn, res in results.items():
                    if res is None:
                        continue
                    _print_run_summary(sn, res)
                print()
    else:
        parser.error(
            "请指定数据输入方式:\n"
            "  方式一: --locations, --inventory, --inbound, --shipping 分别指定文件路径\n"
            "  方式二: -s <scenario> 使用内置样例场景 (peak_inbound / shipping_delay / multi_scenario / all)\n"
            "示例:\n"
            "  python stockyard.py -l loc.json -i inv.json -ib inb.json -sh shp.json\n"
            "  python stockyard.py -s peak_inbound -d 10"
        )


def _print_run_summary(run_name: str, res: dict):
    auto_count = sum(1 for r in res.get("reviews", []) if r.auto_executable)
    confirm_count = sum(1 for r in res.get("reviews", []) if r.needs_confirmation)
    unresolved = len(res.get("unresolved_bottlenecks", []))
    print(f"  📦 {run_name}")
    print(f"     风险: {len(res['risks'])} 项 | 调拨建议: {len(res['suggestions'])} 条 | "
          f"可直接执行: {auto_count} 条 | 需确认: {confirm_count} 条")
    print(f"     调拨后瓶颈: {len(res['bottlenecks'])} 个 | 仍未解决: {unresolved} 个")
    print(f"     风险清单:      {res.get('risks_file', '-')}")
    print(f"     调拨建议:      {res.get('transfers_file', '-')}")
    print(f"     瓶颈分析:      {res.get('bottleneck_file', '-')}")
    print(f"     库容曲线:      {res['chart_file']}")
    print(f"     班组会议报告:  {res['report_file']}")
    print(f"     日志:          {res['log_file']}")


if __name__ == "__main__":
    main()
