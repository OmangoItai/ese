"""从复算后的 Scarf 对照表绘图，不加载 ESE 或策略。"""
import argparse
import csv
from collections import defaultdict
from fractions import Fraction
from math import ceil, hypot
from pathlib import Path
from statistics import fmean, median
from xml.sax.saxutils import escape


INK, MUTED, GRID = "#153449", "#496372", "#dce6eb"
BLUE, COPPER, GREEN = "#235eb7", "#b84e22", "#057965"
GROUPS = ("CCW", "CW", "CONV")
COLORS = (BLUE, COPPER, GREEN)
STARTS = ("P1", "P2", "P3")
WIDTH = 1200


class Chart:
    def __init__(self, height, title, description):
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}" role="img" aria-labelledby="title desc" '
            'font-family="Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif" '
            'style="font-variant-numeric:tabular-nums">',
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(description)}</desc>',
            '<rect width="100%" height="100%" fill="white"/>',
        ]
        self.text(32, 46, title, 28, bold=True)
        self.text(32, 82, description, 17, MUTED)
        self.line(32, 106, WIDTH-32, 106)

    def text(self, x, y, label, size=16, color=INK, anchor="start", bold=False):
        self.parts.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" fill="{color}" '
                          f'text-anchor="{anchor}" font-weight="{700 if bold else 400}">'
                          f'{escape(str(label))}</text>')

    def line(self, x, y, xx, yy, color=GRID, width=1, dash=False):
        pattern = ' stroke-dasharray="5 4"' if dash else ""
        self.parts.append(f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{xx:.2f}" y2="{yy:.2f}" '
                          f'stroke="{color}" stroke-width="{width}"{pattern}/>')

    def circle(self, x, y, color, r=4, fill="white"):
        self.parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{fill}" '
                          f'stroke="{color}" stroke-width="2"/>')

    def curve(self, points, color, width=2.4, opacity=1, label=""):
        parts = []
        command = "M"
        for point in points:
            if point is None:
                command = "M"
            else:
                x, y = point
                parts.append(f"{command}{x:.2f},{y:.2f}")
                command = "L"
        if parts:
            self.parts.append(f'<path d="{" ".join(parts)}" fill="none" stroke="{color}" '
                              f'stroke-opacity="{opacity}" stroke-width="{width}" '
                              f'stroke-linejoin="round" stroke-linecap="round">'
                              f'<title>{escape(label)}</title></path>')

    def arrow(self, a, b, color):
        x, y = a
        dx, dy = b[0]-x, b[1]-y
        length = hypot(dx, dy)
        if length < 0.01:
            return
        u, v = dx/length, dy/length
        self.parts.append(f'<path d="M{x+8*u:.2f},{y+8*v:.2f} L{x-6*u+5*v:.2f},{y-6*v-5*u:.2f} '
                          f'L{x-6*u-5*v:.2f},{y-6*v+5*u:.2f}Z" fill="{color}"/>')

    def save(self, path):
        path.write_text("\n".join([*self.parts, "</svg>", ""]), encoding="utf-8", newline="\n")


def axes(chart, left, top, width, height, xs, ys, reference=None):
    def x(a):
        return left + width*(a-xs[0])/(xs[-1]-xs[0])

    def y(b):
        return top + height*(ys[-1]-b)/(ys[-1]-ys[0])

    for v in xs:
        chart.line(x(v), top, x(v), top+height)
        chart.text(x(v), top+height+24, f"{v:g}", 15, MUTED, "middle")
    for v in ys:
        chart.line(left, y(v), left+width, y(v))
        chart.text(left-10, y(v)+5, f"{v:g}", 15, MUTED, "end")
    if reference:
        a, b = reference
        chart.line(x(a), top, x(a), top+height, "#8da9b9", 1.5, True)
        chart.line(left, y(b), left+width, y(b), "#8da9b9", 1.5, True)
    return x, y


def legend(chart):
    for i, (name, color) in enumerate(zip(STARTS, COLORS)):
        left = 850 + 108*i
        chart.line(left, 37, left+33, 37, color, 3)
        chart.circle(left+16, 37, color)
        chart.text(left+45, 43, name, 17, bold=True)


def read(path, name):
    with (path / f"{name}.csv").open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


def paths(data):
    probes, auctions = defaultdict(list), defaultdict(list)
    for row in read(data, "probe"):
        if row["phase"] == "base":
            key = row["case"]
            if row["good_id"] == "2":
                a = int(row["price"])
            elif row["good_id"] == "3":
                b = int(row["price"])
            else:
                c = int(row["price"])
                probes[key].append((a/c, b/c))
    for row in read(data, "periods"):
        if row["case"].startswith("auction-"):
            point = None
            if int(row["valid"]):
                point = tuple(int(row[f"payment_{g}"])/int(row[f"volume_{g}"]) for g in "ab")
            auctions[row["case"]].append(point)
    return probes, auctions


def probe_chart(probes):
    chart = Chart(560, "只轮换初始禀赋，试探价走出三种路径",
                  "横轴为 A 与 C 的价格比，纵轴为 B 与 C 的价格比。空心点是起点，箭头表示行进方向，黑点是均衡相对价 (1, 1)。")
    legend(chart)
    peak = max(max(p) for points in probes.values() for p in points)
    ticks = [i/2 for i in range(ceil(2*peak)+1)]
    for i, group in enumerate(GROUPS):
        left = 78 + i*386
        chart.text(left, 150, group, 22, bold=True)
        chart.text(left+312, 150, ("逆时针", "顺时针", "靠近均衡")[i], 19, MUTED, "end")
        x, y = axes(chart, left, 180, 312, 312, ticks, ticks, (1, 1))
        for j, (name, color) in enumerate(zip(STARTS, COLORS)):
            key = f"probe-{group}-{name}"
            line = [(x(a), y(b)) for a, b in probes[key]]
            chart.curve(line, color, label=key)
            chart.circle(*line[0], color, 5)
            for t in ([6] if i == 2 else [27, 107]):
                chart.arrow(line[t], line[t+1], color)
        chart.circle(x(1), y(1), "white", 5, INK)
    return chart


def auction_chart(auctions):
    chart = Chart(954, "拍卖成交价的路径与分布",
                  "横轴为 A 的期均价，纵轴为 B 的期均价。上排画出每组十场，缺价处断开。粗线标出种子 0，空心点和实心点分别为首期和末期。")
    for i, (group, color) in enumerate(zip(GROUPS, COLORS)):
        left = 78 + 386*i
        chart.text(left, 150, group, 22, color, bold=True)
        points = [auctions[f"auction-{group}-{j}"] for j in range(10)]
        count = sum(p is not None for line in points for p in line)
        chart.text(left+312, 150, f"{count} / 150 期两品均成交", 17, MUTED, "end")
        ticks = (0, 40, 80, 120, 160, 200)
        x, y = axes(chart, left, 178, 312, 312, ticks, ticks, (40, 20))
        for j in reversed(range(10)):
            series = [(x(p[0]), y(p[1])) if p else None for p in points[j]]
            chart.curve(series, color, 2.5 if not j else 1.6, 1 if not j else .19, f"{group} · {j}")
            if not j:
                for k in (2, 7, 12):
                    a, b = series[k-1:k+1]
                    if a and b and hypot(a[0]-b[0], a[1]-b[1]) > 24:
                        chart.arrow(((a[0]+b[0])/2, (a[1]+b[1])/2), b, color)
                if series[0]:
                    chart.circle(*series[0], color, 5)
                if series[-1]:
                    chart.circle(*series[-1], color, 4, color)
        chart.circle(x(40), y(20), "white", 4, INK)
        x, y = axes(chart, left, 608, 312, 260, (0, 20, 40, 60, 80), (0, 10, 20, 30, 40), (40, 20))
        chart.parts.append(f'<rect x="{x(36.5):.2f}" y="{y(23.5):.2f}" width="{x(43.5)-x(36.5):.2f}" '
                           f'height="{y(16.5)-y(23.5):.2f}" fill="#ffe6ad" stroke="#99610e"/>')
        visible = inside = 0
        for series in points:
            for p in series[-7:]:
                if p and p[0] <= 80 and p[1] <= 40:
                    visible += 1
                    inside += abs(p[0]-40) <= 3.5 and abs(p[1]-20) <= 3.5
                    chart.parts.append(f'<circle cx="{x(p[0]):.2f}" cy="{y(p[1]):.2f}" r="3.7" '
                                       f'fill="{color}" opacity=".62"/>')
        chart.circle(x(40), y(20), "white", 4, INK)
        chart.text(left+156, 930, f"图内 {visible} 期　黄色区间内 {inside} 期", 16, MUTED, "middle")
    chart.text(32, 565, "末七期局部放大", 21, bold=True)
    chart.text(216, 565, "下排仅画出坐标范围内的有效期点。黑点为均衡 (40, 20)，黄色区域内两项价格各离均衡不超过 3.5。", 17, MUTED)
    return chart


def deviation_chart(probes, auctions):
    chart = Chart(740, "价格离均衡还有多远",
                  "纵轴为两项相对偏差的欧氏距离 ρ，零表示恰在均衡。上排按初价分色，下排细线为各场，粗线为各期有效场次的中位数。")
    legend(chart)
    distances = {k: [hypot(p[0]/40-1, p[1]/20-1) if p else None for p in v]
                 for k, v in auctions.items()}
    peak = max((v for values in distances.values() for v in values if v is not None), default=1)
    step = max(1, ceil(peak/4))
    for i, (group, color) in enumerate(zip(GROUPS, COLORS)):
        left = 78 + i*386
        chart.text(left, 150, group, 22, bold=True)
        chart.text(left+312, 150, "试探时间 τ", 17, MUTED, "end")
        x, y = axes(chart, left, 174, 312, 194, (0, 10, 20, 30, 40), (0, 0.5, 1, 1.5, 2))
        for start, line_color in zip(STARTS, COLORS):
            key = f"probe-{group}-{start}"
            curve = [(x(j*.08), y(hypot(a-1, b-1))) for j, (a, b) in enumerate(probes[key])]
            chart.curve(curve, line_color, 2, label=key)
        chart.text(left, 452, group, 22, color, bold=True)
        chart.text(left+312, 452, "拍卖期", 17, MUTED, "end")
        x, y = axes(chart, left, 475, 312, 200, (1, 5, 10, 15), [j*step for j in range(5)])
        paths = []
        for seed in range(10):
            key = f"auction-{group}-{seed}"
            values = distances[key]
            paths.append(values)
            chart.curve([(x(j), y(v)) if v is not None else None for j, v in enumerate(values, 1)],
                        color, 1.6, .25, key)
        centers = []
        for j, values in enumerate(zip(*paths, strict=True), 1):
            valid = [v for v in values if v is not None]
            centers.append((x(j), y(median(valid))) if valid else None)
        chart.curve(centers, color, 3, label=group + " 中位数")
        for point in centers:
            if point:
                chart.circle(*point, color, 2.6, color)
    return chart


def activity_chart(data):
    chart = Chart(676, "十五期内的成交量和家庭效用",
                  "每行是同一种子下的三场拍卖。成交量为全场合计，效用取 15 户在 15 个期末的平均。虚线标出均衡配置的每户效用 20。")
    for j, (name, color) in enumerate(zip(GROUPS, COLORS)):
        x = 794 + 124*j
        chart.circle(x, 37, color, 4, color)
        chart.text(x+14, 43, name, 17, color, bold=True)
    rows = {(r["group"], int(r["run"])): r for r in read(data, "summary") if r["mode"] == "auction"}
    chart.text(42, 151, "种子", 17, MUTED)
    for seed in range(10):
        chart.text(60, 204+seed*42, seed, 17, MUTED, "middle")
    for j, (key, heading) in enumerate(zip(("volume_a", "volume_b", "mean_utility"),
                                           ("商品 A 成交量", "商品 B 成交量", "每户期末效用"))):
        left, width = 119 + 364*j, 292
        chart.text(left, 151, heading, 20, bold=True)
        values = {k: float(Fraction(v[key])) / (10000 if j < 2 else 1) for k, v in rows.items()}
        step = ceil(max(values.values())/400)*100 if j < 2 else 5
        top = 4 * step
        def x(value):
            return left + width*value/top
        for v in range(0, top+1, step):
            ref = j == 2 and v == 20
            chart.line(x(v), 174, x(v), 608, MUTED if ref else GRID, 1.4, ref)
            chart.text(x(v), 637, f"{v:,}", 15, MUTED, "middle")
        for seed in range(10):
            y = 198+42*seed
            chart.line(left, y+21, left+width, y+21)
            for shift, name, color in zip((-9, 0, 9), GROUPS, COLORS):
                chart.circle(x(values[name, seed]), y+shift, color, 3.8, color)
    return chart


def render(data, out):
    probes, auctions = paths(data)
    if len(probes) != 9 or any(len(p) != 500 for p in probes.values()):
        raise ValueError("试探场次或基点不完整")
    if len(auctions) != 30 or any(len(p) != 15 for p in auctions.values()):
        raise ValueError("拍卖场次或期数不完整")
    out.mkdir(parents=True, exist_ok=False)
    probe_chart(probes).save(out / "probe.svg")
    auction_chart(auctions).save(out / "auction.svg")
    deviation_chart(probes, auctions).save(out / "deviation.svg")
    activity_chart(data).save(out / "activity.svg")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="新建图表目录")
    parser.add_argument("--data", type=Path, default=Path(__file__).with_name("data"))
    args = parser.parse_args()
    render(args.data, args.out)
