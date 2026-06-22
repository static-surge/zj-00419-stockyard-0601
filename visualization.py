from typing import List, Dict, Tuple
from models import Location, DaySnapshot, Bottleneck, TransferComparison, ReviewCategory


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
