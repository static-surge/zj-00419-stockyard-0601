from typing import List, Dict, Tuple
from models import (
    Location, DaySnapshot, Bottleneck, TransferComparison, ReviewCategory,
    ScenarioComparisonReport, ScenarioResult, TransferScenarioCoverage,
)


class ChartRenderer:
    def __init__(self, locations: List[Location], width: int = 60):
        self.locations = locations
        self.location_map: Dict[str, Location] = {loc.id: loc for loc in locations}
        self.width = width

    def render_daily_capacity_chart(
        self,
        snapshots: List[DaySnapshot],
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * (self.width + 20) + "╗")
        lines.append("║" + "  未来库容变化曲线 (按库位承重使用率 %)".center(self.width + 18) + "║")
        lines.append("╠" + "═" * (self.width + 20) + "╣")

        header = f"║ {'日期':<12} │ {'库位':<8} │ {'使用率':>8} │ 条形图" + " " * (self.width - 35) + " ║"
        lines.append(header)
        lines.append("║" + "─" * 13 + "┼" + "─" * 10 + "┼" + "─" * 10 + "┼" + "─" * (self.width - 33) + "║")

        for snap in snapshots:
            date_str = snap.day.strftime("%Y-%m-%d")
            for loc in self.locations:
                w, c = snap.location_loads.get(loc.id, (0.0, 0))
                ratio = w / loc.max_weight if loc.max_weight > 0 else 0
                pct = ratio * 100
                bar_len = int(ratio * (self.width - 40))
                bar_len = min(bar_len, self.width - 40)

                if ratio >= 1.0:
                    bar = "█" * bar_len + " ⚠ OVER"
                    color_tag = "[!]"
                elif ratio >= 0.9:
                    bar = "█" * bar_len + "░" * max(0, (self.width - 40) - bar_len)
                    color_tag = "[~]"
                elif ratio >= 0.7:
                    bar = "▓" * bar_len + "░" * max(0, (self.width - 40) - bar_len)
                    color_tag = "[=]"
                else:
                    bar = "▒" * bar_len + "░" * max(0, (self.width - 40) - bar_len)
                    color_tag = "[ ]"

                row = f"║ {date_str:<10} │ {loc.name:<8} │ {color_tag}{pct:>5.1f}% │ {bar} ║"
                lines.append(row)
            lines.append("║" + "─" * 13 + "┼" + "─" * 10 + "┼" + "─" * 10 + "┼" + "─" * (self.width - 33) + "║")

        total_max_weight = sum(loc.max_weight for loc in self.locations)
        lines.append("║" + "─" * 13 + "┴" + "─" * 10 + "┴" + "─" * 10 + "┴" + "─" * (self.width - 33) + "║")

        for snap in snapshots:
            date_str = snap.day.strftime("%Y-%m-%d")
            ratio = snap.total_weight / total_max_weight if total_max_weight > 0 else 0
            pct = ratio * 100
            bar_len = int(ratio * (self.width - 40))
            bar_len = min(bar_len, self.width - 40)
            if ratio >= 0.9:
                bar = "█" * bar_len + "░" * max(0, (self.width - 40) - bar_len)
            else:
                bar = "▒" * bar_len + "░" * max(0, (self.width - 40) - bar_len)
            row = f"║ {date_str:<10}   {'合计':<8}   {pct:>5.1f}%   {bar} ║"
            lines.append(row)

        lines.append("╚" + "═" * (self.width + 20) + "╝")
        lines.append("")
        lines.append("图例: [ ]正常  [=]70%-90%  [~]90%-100%  [!]超重")
        lines.append("")

        return "\n".join(lines)

    def render_total_curve(
        self,
        snapshots: List[DaySnapshot],
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * (self.width + 10) + "╗")
        lines.append("║" + "  全区总库容变化趋势".center(self.width + 8) + "║")
        lines.append("╠" + "═" * (self.width + 10) + "╣")

        total_max_weight = sum(loc.max_weight for loc in self.locations)
        total_max_count = sum(loc.max_count for loc in self.locations)

        max_w = max(s.total_weight for s in snapshots) if snapshots else 1.0
        chart_height = 12
        left_margin = 10

        for row in range(chart_height, -1, -1):
            threshold = (row / chart_height) * max_w
            row_str = f"{threshold:>8.0f}t │"
            for snap in snapshots:
                if snap.total_weight >= threshold:
                    row_str += "█"
                else:
                    row_str += " "
            lines.append("║ " + row_str + " " * (self.width - len(row_str) + left_margin) + " ║")

        axis = "─" * (len(snapshots))
        lines.append("║ " + "─" * 9 + "┼" + axis + " " * (self.width - len(axis) - left_margin) + " ║")

        date_labels = ""
        for i, snap in enumerate(snapshots):
            if i % 2 == 0:
                date_labels += snap.day.strftime("%d")
            else:
                date_labels += " "
        lines.append("║ " + " " * 10 + "│" + date_labels + " " * (self.width - len(date_labels) - left_margin) + " ║")

        lines.append("╚" + "═" * (self.width + 10) + "╝")
        lines.append("")

        lines.append("日期对应:")
        for i, snap in enumerate(snapshots):
            if i % 2 == 0:
                lines.append(f"  {snap.day.strftime('%d')}: {snap.day.strftime('%Y-%m-%d')} | "
                             f"总重{snap.total_weight:.1f}t/{total_max_weight:.0f}t | "
                             f"共{snap.total_count}件/{total_max_count}件")

        return "\n".join(lines)

    def render_before_after_comparison(
        self,
        comparison: TransferComparison,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * (self.width + 30) + "╗")
        lines.append("║" + "  调拨前后库容对比（全区总承重使用率 %）".center(self.width + 28) + "║")
        lines.append("╠" + "═" * (self.width + 30) + "╣")

        total_max_weight = sum(loc.max_weight for loc in self.locations)
        header = f"║ {'日期':<12} │ {'调拨前':>8} │ {'调拨后':>8} │ {'变化':>8} │ 对比条形图" + " " * (self.width - 50) + " ║"
        lines.append(header)
        lines.append("║" + "─" * 13 + "┼" + "─" * 10 + "┼" + "─" * 10 + "┼" + "─" * 10 + "┼" + "─" * (self.width - 48) + "║")

        for i, before_snap in enumerate(comparison.before_snapshots):
            if i >= len(comparison.after_snapshots):
                break
            after_snap = comparison.after_snapshots[i]
            date_str = before_snap.day.strftime("%Y-%m-%d")

            before_pct = before_snap.total_weight / total_max_weight * 100 if total_max_weight > 0 else 0
            after_pct = after_snap.total_weight / total_max_weight * 100 if total_max_weight > 0 else 0
            delta = after_pct - before_pct

            bar_w = self.width - 55
            before_bar_len = int(before_pct / 100 * bar_w / 2)
            after_bar_len = int(after_pct / 100 * bar_w / 2)
            before_bar_len = min(before_bar_len, bar_w // 2)
            after_bar_len = min(after_bar_len, bar_w // 2)

            before_bar = "█" * before_bar_len + "░" * (bar_w // 2 - before_bar_len)
            after_bar = "▓" * after_bar_len + "░" * (bar_w // 2 - after_bar_len)

            delta_sign = "↓" if delta < -0.1 else ("↑" if delta > 0.1 else "→")
            delta_str = f"{delta_sign}{abs(delta):.1f}%"

            if before_pct >= 100 or after_pct >= 100:
                tag = "[!]"
            elif before_pct >= 90 or after_pct >= 90:
                tag = "[~]"
            elif before_pct >= 70 or after_pct >= 70:
                tag = "[=]"
            else:
                tag = "[ ]"

            row = (f"║ {date_str:<10} │ {tag}{before_pct:>5.1f}% │ {tag}{after_pct:>5.1f}% "
                   f"│ {delta_str:>7} │ {before_bar}│{after_bar} ║")
            lines.append(row)

        lines.append("║" + "─" * 13 + "┴" + "─" * 10 + "┴" + "─" * 10 + "┴" + "─" * 10 + "┴" + "─" * (self.width - 48) + "║")
        lines.append("║ " + "图例: ██ 调拨前  ▓▓ 调拨后  │为前后分隔线".ljust(self.width + 27) + " ║")
        lines.append("╚" + "═" * (self.width + 30) + "╝")
        lines.append("")

        return "\n".join(lines)

    def render_released_summary(
        self,
        released_weight: float,
        released_count: int,
        total_max_weight: float,
        total_max_count: int,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 50 + "╗")
        lines.append("║" + "  调拨释放吨位汇总".center(48) + "║")
        lines.append("╠" + "═" * 50 + "╣")

        weight_pct = (released_weight / total_max_weight * 100) if total_max_weight > 0 else 0
        count_pct = (released_count / total_max_count * 100) if total_max_count > 0 else 0

        lines.append(f"║  释放总重量:  {released_weight:>8.1f} t  ({weight_pct:>5.1f}% 全区容量)")
        lines.append(f"║  释放总件数:  {released_count:>8d} 件  ({count_pct:>5.1f}% 全区容量)")

        bar_w = 35
        w_bar_len = min(int(weight_pct / 100 * bar_w), bar_w)
        c_bar_len = min(int(count_pct / 100 * bar_w), bar_w)

        lines.append(f"║  承重释放:  {'█' * w_bar_len}{'░' * (bar_w - w_bar_len)} {weight_pct:.1f}%")
        lines.append(f"║  货位释放:  {'▓' * c_bar_len}{'░' * (bar_w - c_bar_len)} {count_pct:.1f}%")

        if released_weight >= total_max_weight * 0.1:
            assessment = "释放效果显著，可有效缓解库容压力"
        elif released_weight >= total_max_weight * 0.05:
            assessment = "释放效果中等，需配合其他措施"
        else:
            assessment = "释放效果有限，建议关注未解决瓶颈"

        lines.append("║" + "─" * 50 + "║")
        lines.append(f"║  评估: {assessment}".ljust(51) + "║")
        lines.append("╚" + "═" * 50 + "╝")
        lines.append("")

        return "\n".join(lines)

    def render_unresolved_bottlenecks(
        self,
        unresolved: List[Bottleneck],
        before_count: int,
        after_count: int,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 60 + "╗")
        lines.append("║" + "  调拨后仍无法解决的瓶颈".center(58) + "║")
        lines.append("╠" + "═" * 60 + "╣")

        resolved = before_count - after_count
        lines.append(f"║  调拨前瓶颈数: {before_count:>3d}    调拨后瓶颈数: {after_count:>3d}    已缓解: {resolved:>3d}")
        lines.append("║" + "─" * 60 + "║")

        if not unresolved:
            lines.append("║  ✅ 调拨后所有瓶颈均已缓解或消除！".ljust(61) + "║")
        else:
            for i, b in enumerate(unresolved, 1):
                lines.append(f"║  {i}. 库位 {b.location_id} | 起始日 {b.day.strftime('%Y-%m-%d')}")
                lines.append(f"║     {b.description}")
                if b.possible_mitigations:
                    lines.append(f"║     建议措施:")
                    for m in b.possible_mitigations:
                        lines.append(f"║       • {m}")
                if i < len(unresolved):
                    lines.append("║" + "─" * 60 + "║")

        lines.append("╚" + "═" * 60 + "╝")
        lines.append("")

        return "\n".join(lines)

    def render_team_meeting_report(
        self,
        comparison: TransferComparison,
    ) -> str:
        total_max_weight = sum(loc.max_weight for loc in self.locations)
        total_max_count = sum(loc.max_count for loc in self.locations)

        parts = []
        parts.append(self.render_released_summary(
            comparison.released_weight,
            comparison.released_count,
            total_max_weight,
            total_max_count,
        ))
        parts.append(self.render_before_after_comparison(comparison))
        parts.append(self.render_unresolved_bottlenecks(
            comparison.unresolved_bottlenecks,
            len(comparison.before_bottlenecks),
            len(comparison.after_bottlenecks),
        ))

        return "\n".join(parts)

    def render_scenario_comparison_report(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        parts = []
        parts.append(self._render_scenario_risk_summary(report))
        parts.append(self._render_scenario_bottleneck_summary(report))
        parts.append(self._render_scenario_capacity_comparison(report))
        parts.append(self._render_universal_suggestions(report))
        parts.append(self._render_scenario_specific_suggestions(report))
        parts.append(self._render_comprehensive_priority(report))
        parts.append(self._render_scenario_key_events(report))
        return "\n".join(parts)

    def _render_scenario_risk_summary(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 80 + "╗")
        lines.append("║" + "  多情景风险对比总览".center(78) + "║")
        lines.append("╠" + "═" * 80 + "╣")

        header = f"║ {'情景':<16} │ {'总风险':>6} │ {'CRITICAL':>8} │ {'HIGH':>6} │ {'MEDIUM':>6} │ {'LOW':>4} │ 主要风险类型"
        lines.append(header)
        lines.append("║" + "─" * 18 + "┼" + "─" * 8 + "┼" + "─" * 10 + "┼" + "─" * 8 + "┼" + "─" * 8 + "┼" + "─" * 6 + "┼" + "─" * 20 + "║")

        for sr in report.scenarios:
            summary = report.risk_summary_by_scenario.get(sr.scenario_id, {})
            total = summary.get("total", 0)
            by_sev = summary.get("by_severity", {})
            by_type = summary.get("by_type", {})
            top_type = max(by_type, key=by_type.get) if by_type else "-"

            risk_type_name = {
                "OVERWEIGHT": "超重爆仓",
                "OVERCOUNT": "数量超限",
                "WEIGHT_WARNING": "承重预警",
                "EXPIRED": "已过期",
                "EXPIRY_CRITICAL": "保质期紧急",
                "EXPIRY_WARNING": "保质期临近",
                "INBOUND_BLOCKED": "入库受阻",
            }.get(top_type, top_type)

            lines.append(
                f"║ {sr.scenario_name:<14} │ {total:>6} │ {by_sev.get('CRITICAL', 0):>8} │ "
                f"{by_sev.get('HIGH', 0):>6} │ {by_sev.get('MEDIUM', 0):>6} │ "
                f"{by_sev.get('LOW', 0):>4} │ {risk_type_name}"
            )

        lines.append("╚" + "═" * 80 + "╝")
        lines.append("")
        return "\n".join(lines)

    def _render_scenario_bottleneck_summary(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 70 + "╗")
        lines.append("║" + "  多情景瓶颈对比".center(68) + "║")
        lines.append("╠" + "═" * 70 + "╣")

        header = f"║ {'情景':<16} │ {'瓶颈总数':>8} │ {'未解决':>8} │ 评估"
        lines.append(header)
        lines.append("║" + "─" * 18 + "┼" + "─" * 10 + "┼" + "─" * 10 + "┼" + "─" * 30 + "║")

        for sr in report.scenarios:
            bn_summary = report.bottleneck_summary_by_scenario.get(sr.scenario_id, {})
            total_bn = bn_summary.get("total", 0)
            unresolved = bn_summary.get("unresolved", 0)
            if unresolved == 0:
                assessment = "✅ 调拨可完全缓解"
            elif unresolved <= 2:
                assessment = "⚠️ 少量瓶颈需额外措施"
            else:
                assessment = "🔴 需紧急协调处理"
            lines.append(f"║ {sr.scenario_name:<14} │ {total_bn:>8} │ {unresolved:>8} │ {assessment}")

        lines.append("╚" + "═" * 70 + "╝")
        lines.append("")
        return "\n".join(lines)

    def _render_scenario_capacity_comparison(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * (self.width + 30) + "╗")
        lines.append("║" + "  各情景全区库容变化对比（首日/末日承重使用率 %）".center(self.width + 28) + "║")
        lines.append("╠" + "═" * (self.width + 30) + "╣")

        total_max_weight = sum(loc.max_weight for loc in self.locations)

        header = f"║ {'情景':<16} │ {'首日':>8} │ {'末日':>8} │ {'峰值':>8} │ 变化趋势"
        lines.append(header)
        lines.append("║" + "─" * 18 + "┼" + "─" * 10 + "┼" + "─" * 10 + "┼" + "─" * 10 + "┼" + "─" * (self.width - 50) + "║")

        for sr in report.scenarios:
            if not sr.snapshots:
                continue
            first_pct = sr.snapshots[0].total_weight / total_max_weight * 100 if total_max_weight > 0 else 0
            last_pct = sr.snapshots[-1].total_weight / total_max_weight * 100 if total_max_weight > 0 else 0
            peak_pct = max(s.total_weight for s in sr.snapshots) / total_max_weight * 100 if total_max_weight > 0 and sr.snapshots else 0
            delta = last_pct - first_pct
            trend = f"{'↑' if delta > 0 else '↓'}{abs(delta):.1f}%"

            bar_w = self.width - 58
            first_bar_len = min(int(first_pct / 100 * bar_w), bar_w)
            last_bar_len = min(int(last_pct / 100 * bar_w), bar_w)
            trend_bar = "▒" * first_bar_len + "█" * (last_bar_len - first_bar_len) + "░" * max(0, bar_w - max(first_bar_len, last_bar_len))

            lines.append(
                f"║ {sr.scenario_name:<14} │ {first_pct:>6.1f}% │ {last_pct:>6.1f}% │ "
                f"{peak_pct:>6.1f}% │ {trend_bar} {trend}"
            )

        lines.append("╚" + "═" * (self.width + 30) + "╝")
        lines.append("")
        return "\n".join(lines)

    def _render_universal_suggestions(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 80 + "╗")
        lines.append("║" + "  🌟 通用调拨建议（全部情景均有效）".center(78) + "║")
        lines.append("╠" + "═" * 80 + "╣")

        if not report.universal_suggestions:
            lines.append("║  无通用调拨建议".ljust(81) + "║")
        else:
            for i, cov in enumerate(report.universal_suggestions, 1):
                to_str = "🚚 直接发货" if cov.to_location == "SHIP" else f"→ 库位 {cov.to_location}"
                lines.append(f"║  {i}. [{cov.priority:3d}] {cov.material_id}")
                lines.append(f"║      从 {cov.from_location} {to_str}")
                lines.append(f"║      原因: {cov.reason}")
                scenario_names = [sr.scenario_name for sr in report.scenarios if sr.scenario_id in cov.scenario_ids]
                lines.append(f"║      ✅ 通用情景: {', '.join(scenario_names)}")
                if cov.expected_benefit:
                    benefit_parts = []
                    if "freed_weight" in cov.expected_benefit:
                        benefit_parts.append(f"腾位{cov.expected_benefit['freed_weight']:.1f}t")
                    if "freed_count" in cov.expected_benefit:
                        benefit_parts.append(f"腾位{cov.expected_benefit['freed_count']}件")
                    if benefit_parts:
                        lines.append(f"║      预期收益: {' | '.join(benefit_parts)}")
                if i < len(report.universal_suggestions):
                    lines.append("║" + "─" * 80 + "║")

        lines.append("╚" + "═" * 80 + "╝")
        lines.append("")
        return "\n".join(lines)

    def _render_scenario_specific_suggestions(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 80 + "╗")
        lines.append("║" + "  ⚡ 情景特定调拨建议（仅在部分情景有效）".center(78) + "║")
        lines.append("╠" + "═" * 80 + "╣")

        has_any = False
        for sr in report.scenarios:
            items = report.scenario_specific_suggestions.get(sr.scenario_id, [])
            if not items:
                continue
            has_any = True
            lines.append(f"║  ── 仅在「{sr.scenario_name}」情景下有效的建议 ({len(items)} 条) ──")
            for i, cov in enumerate(items, 1):
                to_str = "🚚 直接发货" if cov.to_location == "SHIP" else f"→ 库位 {cov.to_location}"
                lines.append(f"║  {i}. [{cov.priority:3d}] {cov.material_id}")
                lines.append(f"║      从 {cov.from_location} {to_str}")
                lines.append(f"║      原因: {cov.reason}")
                scenario_names = [s.scenario_name for s in report.scenarios if s.scenario_id in cov.scenario_ids]
                lines.append(f"║      🎯 适用情景: {', '.join(scenario_names)}")
                if i < len(items):
                    lines.append("║" + "─" * 80 + "║")

        if not has_any:
            lines.append("║  无情景特定的调拨建议（所有建议均为通用建议）".ljust(81) + "║")

        lines.append("╚" + "═" * 80 + "╝")
        lines.append("")
        return "\n".join(lines)

    def _render_comprehensive_priority(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 80 + "╗")
        lines.append("║" + "  🏆 综合优先级排序（跨情景加权 + 情景覆盖度加成）".center(78) + "║")
        lines.append("╠" + "═" * 80 + "╣")

        if not report.comprehensive_priority_suggestions:
            lines.append("║  无调拨建议".ljust(81) + "║")
        else:
            header = f"║ {'#':>3} │ {'优先级':>6} │ {'物料':>20} │ {'路线':>24} │ {'覆盖':>6} │ 类型"
            lines.append(header)
            lines.append("║" + "─" * 5 + "┼" + "─" * 8 + "┼" + "─" * 22 + "┼" + "─" * 26 + "┼" + "─" * 8 + "┼" + "─" * 10 + "║")

            for i, cov in enumerate(report.comprehensive_priority_suggestions, 1):
                to_str = "发货" if cov.to_location == "SHIP" else f"→{cov.to_location}"
                coverage = f"{len(cov.scenario_ids)}/{len(report.scenarios)}"
                stype = "🌟通用" if cov.is_universal else "⚡特定"
                mat_short = cov.material_id[:20]
                route = f"{cov.from_location[:10]}{to_str[:12]}"
                lines.append(
                    f"║ {i:>3} │ {cov.priority:>6} │ {mat_short:>20} │ {route:>24} │ {coverage:>6} │ {stype}"
                )

        lines.append("╚" + "═" * 80 + "╝")
        lines.append("")
        lines.append("  说明: 优先级 = 各情景平均优先级 + 情景覆盖数×15; 🌟通用=所有情景有效, ⚡特定=部分情景有效")
        lines.append("")
        return "\n".join(lines)

    def _render_scenario_key_events(
        self,
        report: ScenarioComparisonReport,
    ) -> str:
        lines = []
        lines.append("")
        lines.append("╔" + "═" * 80 + "╗")
        lines.append("║" + "  📋 各情景关键事件日志".center(78) + "║")
        lines.append("╠" + "═" * 80 + "╣")

        for sr in report.scenarios:
            lines.append(f"║  ── 情景: {sr.scenario_name} ──")
            lines.append(f"║  {sr.description}")
            lines.append("║" + "─" * 80 + "║")
            if not sr.key_events:
                lines.append("║  无关键事件")
            else:
                for evt in sr.key_events:
                    evt_display = evt[:76] if len(evt) > 76 else evt
                    lines.append(f"║  {evt_display}")
            lines.append("║" + "─" * 80 + "║")

        lines.append("╚" + "═" * 80 + "╝")
        lines.append("")
        return "\n".join(lines)
