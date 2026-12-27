"""用 48 场双向拍卖的输入和已交收明细绘制报告插图。仅依赖标准库。"""

from math import ceil, floor
from statistics import fmean
from xml.sax.saxutils import escape


WIDTH = 1120
INK, MUTED, LINE = "#14343d", "#49636d", "#dae4e7"
BUYER, SELLER = "#275dcc", "#954c98"
U, C = "ZI-U", "ZI-C"
COLOR = {U: "#bf4d23", C: "#08796b"}


class Figure:
    def __init__(self, height, title, description):
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}" role="img" '
            'font-family="system-ui, Microsoft YaHei, PingFang SC, sans-serif" '
            'style="font-variant-numeric:tabular-nums">',
            f"<title>{escape(title)}</title><desc>{escape(description)}</desc>",
            '<rect width="100%" height="100%" fill="#fff"/>',
        ]
        self.text(30, 42, title, 26, bold=True)
        self.text(30, 76, description, 17, MUTED)
        self.line(30, 98, WIDTH - 30, 98)

    def text(self, x, y, value, size=16, color=INK, align="start", bold=False):
        self.parts.append(
            f'<text x="{x:.2f}" y="{y:.2f}" fill="{color}" text-anchor="{align}" '
            f'font-size="{size}" font-weight="{700 if bold else 400}">{escape(str(value))}</text>'
        )

    def rect(self, x, y, w, h, color):
        self.parts.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{color}"/>'
        )

    def line(self, x1, y1, x2, y2, color=LINE, width=1, dashed=False):
        dash = ' stroke-dasharray="7 5"' if dashed else ""
        self.parts.append(
            f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="{width}"{dash}/>'
        )

    def point(self, x, y, group, radius):
        if group == U:
            self.parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius}" fill="{COLOR[U]}"/>')
        else:
            self.rect(x - radius, y - radius, 2 * radius, 2 * radius, COLOR[C])

    def legend(self, groups=True):
        for i, group in enumerate((U, C)):
            x = 746 + 184 * i
            if groups:
                self.point(x + 8, 35, group, 6)
                self.text(x + 25, 41, ("ZI-U  允许亏本", "ZI-C  禁止亏本")[i], 17)
            else:
                self.rect(x, 27, 16, 16, (BUYER, SELLER)[i])
                self.text(x + 25, 41, ("买方", "卖方")[i], 17)

    def write(self, path):
        path.write_text("\n".join([*self.parts, "</svg>", ""]), encoding="utf-8", newline="\n")


def _panel(fig, index, market, detail, y_ticks):
    """四个市场共用的两行两列坐标系。"""
    x = 74 + 548 * (index % 2)
    top = 174 + 314 * (index // 2)
    width, height = 452, 208
    fig.text(x - 44, top - 39, f"市场 {market}", 21, bold=True)
    fig.text(x + width, top - 39, detail, 17, MUTED, "end")

    def y(value):
        return top + height * (y_ticks[-1] - value) / (y_ticks[-1] - y_ticks[0])

    for price in y_ticks:
        fig.line(x, y(price), x + width, y(price))
        fig.text(x - 12, y(price) + 5, price, 15, MUTED, "end")
    fig.line(x, top, x, top + height, "#aac0c6")
    fig.line(x, top + height, x + width, top + height, "#aac0c6")
    return x, width, y


def _tick(fig, x, base, value):
    fig.line(x, base, x, base + 5, "#aac0c6")
    fig.text(x, base + 25, value, 15, MUTED, "middle")


def _supply(markets):
    fig = Figure(742, "四个市场的供需阶梯",
                 "横轴为累计数量（件），纵轴为单价（货币单位／件）。阴影区间内，买方价值与卖方成本相等，总剩余达到最大。")
    fig.line(780, 35, 817, 35, BUYER, 4)
    fig.text(828, 41, "买方价值", 17)
    fig.line(946, 35, 983, 35, SELLER, 4, True)
    fig.text(994, 41, "卖方成本", 17)
    for i, (market, (values, costs)) in enumerate(markets.items()):
        # 同一侧六人的逐件数据相同，每一级台阶横跨六件。
        pairs = list(zip(values, costs, strict=True))
        low = 6 * sum(v > c for v, c in pairs)
        high = 6 * sum(v >= c for v, c in pairs)
        price = next(v for v, c in pairs if v == c)
        bottom = 20 * floor((min(costs) - 1) / 20)
        ceiling = 20 * ceil((max(*values, *costs) + 1) / 20)
        detail = f"均衡价 {price}　最优成交量 {low}–{high} 件"
        x, width, y = _panel(fig, i, market, detail, range(bottom, ceiling + 1, 20))
        step = width / len(values)
        fig.parts.append(
            f'<rect x="{x + step * low / 6:.2f}" y="{y(ceiling):.2f}" '
            f'width="{step * (high - low) / 6:.2f}" height="{y(bottom) - y(ceiling):.2f}" '
            'fill="#08796b" opacity=".10"/>'
        )
        for j in range(len(values) + 1):
            _tick(fig, x + step * j, y(bottom), 6 * j)
        for series, color in ((values, BUYER), (costs, SELLER)):
            for j, value in enumerate(series):
                left = x + j * step
                if j:
                    fig.line(left, y(series[j - 1]), left, y(value), color, 3, color == SELLER)
                fig.line(left, y(value), left + step, y(value), color, 4, color == SELLER)
    return fig


def _prices(markets, trades):
    fig = Figure(742, "种子 0 的逐笔成交价",
                 "横轴为各组内的成交序号，纵轴为成交单价（货币单位／件）。同一序号的两组标记左右错开。")
    fig.legend()
    for i, market in enumerate(markets):
        prices = {}
        for group in (U, C):
            rows = [r for r in trades if r["market"] == market and r["group"] == group and r["seed"] == 0]
            prices[group] = [r["price"] for r in sorted(rows, key=lambda r: r["tick"])]
        detail = f"ZI-U 成交 {len(prices[U])} 笔　ZI-C 成交 {len(prices[C])} 笔"
        x, width, y = _panel(fig, i, market, detail, range(0, 201, 50))
        count = max(1, len(prices[U]), len(prices[C]))
        pitch = width / count
        for j in range(1, count + 1):
            if j == 1 or j % 6 == 0:
                _tick(fig, x + (j - 0.5) * pitch, y(0), j)
        for group, shift in ((U, -3.2), (C, 3.2)):
            for j, price in enumerate(prices[group]):
                fig.point(x + (j + 0.5) * pitch + shift, y(price), group, 3)
    return fig


def _efficiency(markets, periods):
    fig = Figure(538, "相同种子下的配置效率",
                 "横轴为配置效率（%），每行连接同一种子的两次观测。圆点略靠上，方块略靠下，便于区分相同或接近的数值。")
    fig.legend()
    rates = {(r["market"], r["group"], r["seed"]): r["efficiency_pct"] for r in periods}
    lower = min(80, floor(min(rates.values()) / 10) * 10)
    spacing = 10 if lower >= 60 else 20
    lower = floor(lower / spacing) * spacing
    fig.text(33, 137, "种子", 17, MUTED)
    fig.rect(25, 398, 1070, 89, "#f1f6f7")
    for seed in range(6):
        fig.text(50, 177 + seed * 41, seed, 17, MUTED, "middle")
    fig.text(33, 432, "均值", 17, bold=True)
    for i, market in enumerate(markets):
        left = 105 + 252 * i
        width = 216
        fig.text(left + width / 2, 137, f"市场 {market}", 20, align="middle", bold=True)

        def x(rate):
            return left + width * (rate - lower) / (100 - lower)

        for value in range(lower, 101, spacing):
            fig.line(x(value), 153, x(value), 443)
            fig.text(x(value), 517, value, 15, MUTED, "middle")
        for row in range(7):
            y = 171 + row * 41 if row < 6 else 426
            if row < 6:
                u, c = (rates[market, group, row] for group in (U, C))
            else:
                u, c = (fmean(rates[market, group, seed] for seed in range(6)) for group in (U, C))
                fig.text(left + 10, 472, f"{u:.2f}%", 18, COLOR[U], bold=True)
                fig.text(left + width - 10, 472, f"{c:.2f}%", 18, COLOR[C], "end", True)
            fig.line(x(u), y - 6, x(c), y + 6, "#9cb0b9", 2)
            fig.point(x(u), y - 6, U, 5)
            fig.point(x(c), y + 6, C, 5)
    return fig


def _profits(markets, trades):
    fig = Figure(580, "买卖双方的累计亏损",
                 "按市场和组别汇总六个种子的逐笔亏损。只计亏损额的绝对值，盈利不抵扣亏损。")
    fig.legend(groups=False)
    losses = {(m, g): [0, 0] for m in markets for g in (U, C)}
    for trade in trades:
        amounts = losses[trade["market"], trade["group"]]
        for i, key in enumerate(("buyer_profit", "seller_profit")):
            amounts[i] += max(0, -trade[key])
    largest = max(1, max(map(sum, losses.values())))
    unit = 10 ** max(0, len(str(largest)) - 2)
    step = ceil(largest / (5 * unit)) * unit
    left, width = 188, 554
    fig.text(33, 135, "市场", 17, MUTED)
    fig.text(105, 135, "组别", 17, MUTED)
    fig.text(left, 135, "累计亏损（货币单位）", 17, MUTED)
    for right, name in zip((846, 960, 1085), ("买方", "卖方", "合计")):
        fig.text(right, 135, name, 17, MUTED, "end")
    for i in range(6):
        x = left + width * i / 5
        fig.line(x, 153, x, 528)
        fig.text(x, 555, f"{step * i:,}", 15, MUTED, "middle")
    for i, market in enumerate(markets):
        y = 178 + 96 * i
        if i:
            fig.line(30, y - 28, WIDTH - 30, y - 28)
        fig.text(50, y + 26, market, 20, align="middle", bold=True)
        for j, group in enumerate((U, C)):
            cy = y + 40 * j
            fig.text(105, cy + 6, group, 17, COLOR[group], bold=True)
            buyer, seller = losses[market, group]
            x = left
            for value, color in ((buyer, BUYER), (seller, SELLER)):
                length = width * value / (5 * step)
                if value:
                    fig.rect(x, cy - 11, length, 22, color)
                x += length
            for right, value in zip((846, 960, 1085), (buyer, seller, buyer + seller)):
                fig.text(right, cy + 6, f"{value:,}", 17, INK, "end", right == 1085)
    return fig


def render(directory, markets, periods, trades):
    """写入四幅可在 Markdown 直接引用的独立 SVG。"""
    directory.mkdir(parents=True, exist_ok=True)
    _supply(markets).write(directory / "supply-demand.svg")
    _prices(markets, trades).write(directory / "prices.svg")
    _efficiency(markets, periods).write(directory / "efficiency.svg")
    _profits(markets, trades).write(directory / "profits.svg")
