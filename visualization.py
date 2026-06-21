from typing import List, Dict, Tuple
from models import Location, DaySnapshot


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
