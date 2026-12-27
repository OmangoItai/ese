"""由已交收的记录和独立理论量价生成报告中的五张 SVG。"""
from math import hypot, log2
from xml.sax.saxutils import escape

from .theory import CASES, EQUILIBRIUM as EQ

INK, MUTED, GRID = "#142f40", "#4a6272", "#dce5ea"
DEMAND, SUPPLY = "#3e5667", "#8d669c"
STYLES = {
    "convergent": ("收敛", "#00796e"),
    "constant": ("等幅", "#2859b2"),
    "divergent": ("发散", "#bd4e20"),
}


class Figure:
    def __init__(self, height, title, description):
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="{height}" '
            f'viewBox="0 0 1200 {height}" role="img" aria-labelledby="title description" '
            'font-family="Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif" '
            'style="font-variant-numeric:tabular-nums">',
            f'<title id="title">{escape(title)}</title><desc id="description">{escape(description)}</desc>',
            '<rect width="1200" height="100%" fill="#fff"/>',
        ]
        self.text(32, 48, title, 30, bold=True)
        self.text(32, 84, description, 18, MUTED)
        self.line(32, 108, 1168, 108)

    def text(self, x, y, value, size=17, color=INK, align="start", bold=False):
        self.parts.append(
            f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" fill="{color}" '
            f'text-anchor="{align}" font-weight="{700 if bold else 400}">{escape(str(value))}</text>')

    def line(self, x, y, xx, yy, color=GRID, width=1, dashed=False):
        dash = ' stroke-dasharray="6 5"' if dashed else ""
        self.parts.append(
            f'<line x1="{x:.2f}" x2="{xx:.2f}" y1="{y:.2f}" y2="{yy:.2f}" '
            f'stroke="{color}" stroke-width="{width}"{dash}/>')

    def point(self, x, y, color, radius=5, fill="white"):
        self.parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius}" fill="{fill}" '
                          f'stroke="{color}" stroke-width="2.6"/>')

    def arrow(self, x, y, xx, yy, color):
        self.line(x, y, xx, yy, color, 2.6)
        length = hypot(xx - x, yy - y)
        if length < 14:
            return
        ux, uy = (xx - x) / length, (yy - y) / length
        x, y = (x + xx) / 2, (y + yy) / 2
        self.parts.append(f'<path d="M{x+6*ux:.2f},{y+6*uy:.2f} '
                          f'L{x-5*ux+5*uy:.2f},{y-5*uy-5*ux:.2f} '
                          f'L{x-5*ux-5*uy:.2f},{y-5*uy+5*ux:.2f}Z" fill="{color}"/>')

    def selectors(self, points, color):
        # 为每个经济期保留坐标标记，使导出的 SVG 与随附图一致。
        for t, (x, y) in enumerate(points, 1):
            self.parts.append(f'<circle data-period="{t}" cx="{x:.2f}" cy="{y:.2f}" '
                              f'r="10" fill="none" stroke="{color}" stroke-width="3" opacity="0"/>')

    def save(self, file):
        file.write_text("\n".join(self.parts + ["</svg>", ""]), encoding="utf-8", newline="\n")


def panels(fig, groups):
    for i, (case, rows) in enumerate(groups):
        left = 32 + i * 388
        name, color = STYLES[case.name]
        fig.text(left, 151, name, 23, color, bold=True)
        r = case.numerator / case.denominator
        fig.text(left + 69, 151, f"r = {r:g}", 18, MUTED)
        yield left, color, r, rows


def series(groups, field):
    price = field == "price"
    unit = "单价（货币单位／件）" if price else "数量（件）"
    description = f"纵轴为{unit}，横轴为经济期。虚线标出均衡值 {EQ:,}。发散组使用更宽的纵轴范围。"
    f = Figure(464, "丰收后的十期成交单价" if price else "丰收后的十期交付数量", description)
    f.line(872, 40, 912, 40, INK, 3)
    f.text(925, 46, "理论解")
    f.point(1036, 40, INK)
    f.text(1053, 46, "ESE 成交")
    for left, color, _, rows in panels(f, groups):
        start, end = left + 66, left + 350
        extent = max(abs(row[field] - EQ) for row in rows)

        def y(value):
            return 283 - 98 * (value - EQ) / extent

        f.text(end, 151, f"第 10 期   {rows[-1][field]:,}", 17, color, "end", True)
        for value in (EQ + extent, EQ, EQ - extent):
            f.line(start, y(value), end, y(value), "#9badb8" if value == EQ else GRID, 1.3, value == EQ)
            f.text(start - 10, y(value) + 5, f"{value:,}", 15, MUTED, "end")
        f.line(start, 402, end, 402, MUTED)
        xs = [start + (end - start) * (row["period"] - 1) / 9 for row in rows]
        curve = [(x, y(row["theory_" + field])) for x, row in zip(xs, rows)]
        for a, b in zip(curve, curve[1:]):
            f.line(*a, *b, color, 2.8)
        for x, row in zip(xs, rows):
            f.point(x, y(row[field]), color, 4.8)
            f.text(x, 430, row["period"], 16, MUTED, "middle")
        f.selectors([(x, y(row[field])) for x, row in zip(xs, rows)], color)
    return f


def cobweb(groups):
    f = Figure(578, "从一次丰收到三种蛛网路径", "先横向调整下期产量，再竖向确定成交价。黑点是均衡点，空心圆是成交点。发散组的坐标范围更大。")
    f.line(850, 40, 890, 40, DEMAND, 2.5)
    f.text(902, 46, "需求曲线")
    f.line(1010, 40, 1050, 40, SUPPLY, 2.5, True)
    f.text(1062, 46, "供给曲线")
    for left, color, r, rows in panels(f, groups):
        ox, oy, half = left + 208, 332, 144
        span = max(abs(row["quantity"] - EQ) for row in rows)
        scale = 112 / span
        f.text(ox + half, 151, f"第 10 期偏离   {abs(rows[-1]['price']-EQ):,}", 17,
               color, "end", True)
        for direction in (-1, 0, 1):
            offset = direction * 112
            label = f"{EQ + direction*span:,}"
            f.line(ox + offset, oy - half, ox + offset, oy + half)
            f.line(ox - half, oy - offset, ox + half, oy - offset)
            f.text(ox - half - 8, oy - offset + 5, label, 15, MUTED, "end")
            f.text(ox + offset, oy + half + 26, label, 15, MUTED, "middle")
        f.line(ox - half, oy - half, ox - half, oy + half, MUTED)
        f.line(ox - half, oy + half, ox + half, oy + half, MUTED)
        f.text(left, 193, "价格 P", 16, INK)
        f.text(ox, 543, "数量 Q（件）", 17, INK, "middle")
        f.line(ox - half, oy - half, ox + half, oy + half, DEMAND, 2.2)
        dy = half / max(1, r)
        f.line(ox - dy*r, oy + dy, ox + dy*r, oy - dy, SUPPLY, 2.5, True)
        points = [(ox + (row["quantity"] - EQ)*scale, oy - (row["price"] - EQ)*scale) for row in rows]
        # 等幅组往复经过同一个矩形，只画每条有向边一次。
        for (x, y), (xx, yy) in dict.fromkeys(zip(points, points[1:])):
            f.arrow(x, y, xx, y, color)
            f.arrow(xx, y, xx, yy, color)
        for x, y in dict.fromkeys(points):
            if hypot(x - ox, y - oy) > 9:
                f.point(x, y, color, 4.5)
        f.point(ox, oy, "white", 5.4, INK)
        f.selectors(points, color)
    return f


def amplitudes(groups):
    f = Figure(514, "同样偏离 512，十期后相差多远？",
               "三组共用对数纵轴，每上升一格，偏离均衡价的绝对值扩大 8 倍。横轴为经济期。")
    def y(size):
        return 440 - 19 * log2(size)

    for level in range(6):
        value = 8 ** level
        f.line(110, y(value), 924, y(value))
        f.text(92, y(value)+6, f"{value:,}", 17, MUTED, "end")
    for t in range(10):
        f.text(110 + 90*t, 478, t + 1, 18, MUTED, "middle")
    for case, rows in groups:
        name, color = STYLES[case.name]
        gaps = [abs(row["price"] - EQ) for row in rows]
        points = [(110 + 90*i, y(a)) for i, a in enumerate(gaps)]
        for a, b in zip(points, points[1:]):
            f.line(*a, *b, color, 3.2)
        for x, yy in points[1:]:
            f.point(x, yy, color, 4.8)
        f.selectors(points, color)
        f.text(952, y(gaps[-1]) + 7, name, 20, color, bold=True)
        f.text(1156, y(gaps[-1]) + 7, f"{gaps[-1]:,}", 23, color, "end", True)
    f.point(110, y(gaps[0]), INK, 5)
    return f


def intervention(groups, trials):
    f = Figure(378, "首笔成交单价提高 2，下一期的量价怎样变化？",
               "只改变第一期成交价，成交量仍为 33,280 件。下图为第二期干预值减去各组原值。")
    f.text(570, 153, "成交单价变化（货币单位／件）", 18, INK, "end", True)
    f.text(630, 153, "交付数量变化（件）", 18, INK, bold=True)
    f.line(600, 174, 600, 351, MUTED, 1.4)
    for i, (case, rows) in enumerate(groups):
        name, color = STYLES[case.name]
        yy = 206 + 57*i
        f.text(36, yy + 6, name, 20, color, bold=True)
        f.text(106, yy + 6, f"r = {case.numerator / case.denominator:g}", 16, MUTED)
        for field, sign in (("price", -1), ("quantity", 1)):
            delta = trials[case.name][field] - rows[1][field]
            end = 600 + 113 * delta
            f.line(600 + 2*sign, yy, end, yy, color, 17)
            f.text(end + 14*sign, yy + 7, f"{delta:+}", 20, color, "end" if sign < 0 else "start", True)
    return f


def render(folder, rows):
    folder.mkdir(parents=True, exist_ok=False)
    groups = [(case, [r for r in rows if r["case"] == case.name and not r["premium"]])
              for case in CASES if not case.premium]
    trials = {r["case"]: r for r in rows if r["premium"] and r["period"] == 2}
    series(groups, "price").save(folder / "prices.svg")
    series(groups, "quantity").save(folder / "quantities.svg")
    cobweb(groups).save(folder / "cobweb.svg")
    amplitudes(groups).save(folder / "amplitude.svg")
    intervention(groups, trials).save(folder / "intervention.svg")
