"""Draw recipe dependencies without assigning deliveries to specific firms."""
from collections import defaultdict
from html import escape
import re
from unicodedata import east_asian_width


def _width(labels, minimum):
    # Reserve a full em for CJK and some extra room for font substitution.
    widths = (sum(12 if east_asian_width(c) == "Na" and c not in "MW@" else 17
                  for c in label) for label in labels)
    return max(minimum, 28 + max(widths, default=0))


def _recipe_lines(key, recipe):
    candidates = ("候选企业未确定" if recipe.suppliers is None
                  else f"候选企业 {sum(map(len, recipe.suppliers))} 家")
    detail = " · ".join((*recipe.industries, candidates))
    name = f"R{key} · {recipe.name}"
    lines = [name if recipe.inputs else name + " · 无商品投入", detail]
    if recipe.starts is not None and recipe.completions is not None:
        lines.append(f"计划开工 {recipe.starts} 倍 · 期内完工 {recipe.completions} 倍")
    return lines


def _positions(edges, top, bottom):
    """Center each shared good near its incident ports, keeping nodes disjoint."""
    by_good = defaultdict(list)
    for good, y, _ in edges:
        by_good[good].append(y)
    centers = sorted((sum(rows) // len(rows), good) for good, rows in by_good.items())
    low, high = top + 27, bottom - 54 * len(centers) + 27
    result = {}
    for target, good in centers:
        result[good] = max(low, min(target, high))
        low = result[good] + 54
        high += 54
    return result


def network_svg(report) -> str:
    """Join producing and consuming recipes through one node per shared good.

    A recipe can occur in both columns. This keeps cycles visible without
    expanding every pair of upstream and downstream candidates.
    """
    from .analysis_view import number

    source = "声明预览" if report.source == "preview" else "正式生成记录"
    labels = {g: f"G{g} · {row.name}" for g, row in report.input_output.items()}
    top = 56

    def column(field):
        nodes, edges, bottom = [], [], top
        for key, recipe in report.paths.items():
            basket = getattr(recipe, field)
            if not basket:
                continue
            lines = _recipe_lines(key, recipe)
            height = max(38 + len(lines) * 22, 54 * len(basket))
            center = bottom + height // 2
            nodes.append((center, lines, height - 22))
            for i, (good, qty) in enumerate(basket.items()):
                edges.append((good, center + 42 * i - 21 * (len(basket) - 1), number(qty)))
            bottom += height
        return nodes, edges, bottom

    producers, outputs, left_end = column("outputs")
    consumers, inputs, right_end = column("inputs")
    bottom = max(left_end, right_end, top + 54 * len({g for g, _, _ in inputs + outputs}))
    centers = _positions(inputs + outputs, top, bottom)
    goods = _width((labels[g] for g in centers), 150)
    side = _width((line for _, lines, _ in producers for line in lines), 240)
    tag = _width((qty for _, _, qty in inputs + outputs), 48)
    gap = 68 + tag
    middle = 20 + side + gap
    right = middle + goods + gap
    width, height = right + side + 20, max(bottom + 12, 130)
    ink, green, blue = "#14343d", "#08796b", "#275dcc"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" text-anchor="middle" '
        'font-family="system-ui, Microsoft YaHei, sans-serif">',
        '<title>产业关系图</title>',
        f'<desc>按声明配方标注每倍投入和产出。候选企业来自{source}。</desc>',
        '<rect width="100%" height="100%" fill="#f7fafb" rx="12"/>',
    ]

    def text(x, y, label, color=ink, size=14, weight=500):
        clean = re.sub(r"[\x00-\x1f\ufffe\uffff]", " ", label)
        parts.append(f'<text x="{x}" y="{y + 5}" font-size="{size}" '
                     f'font-weight="{weight}" fill="{color}">{escape(clean)}</text>')

    def box(x, y, w, h, fill, stroke):
        parts.append(f'<rect x="{x}" y="{y - h // 2}" width="{w}" height="{h}" '
                     f'rx="8" fill="{fill}" stroke="{stroke}"/>')

    if not producers:
        text(width // 2, height // 2, "未声明生产配方")
        return "".join(parts) + "</svg>"
    text(width // 2, 27, "商品 · 每倍份数", weight=650)
    for good, y in centers.items():
        box(middle, y, goods, 42, "#ffffff", ink)
        text(middle + goods // 2, y, labels[good], weight=650)

    for upstream, nodes, edges, color in ((True, producers, outputs, blue),
                                           (False, consumers, inputs, green)):
        x = 20 if upstream else right
        title = "上游产出" if upstream else "下游投入"
        text(x + side // 2, 27, f"{title} · 候选企业来自{source}", color, weight=650)
        if not nodes:
            text(x + side // 2, (top + bottom) // 2, "没有使用商品的配方")
        for y, lines, height in nodes:
            box(x, y, side, height, ink, ink)
            for i, line in enumerate(lines):
                text(x + side // 2, y + i * 22 - 11 * (len(lines) - 1), line,
                     "#ffffff" if not i else "#d2e7ee", 15 if not i else 13, 650 if not i else 500)
        for good, y, qty in edges:
            a, b = (x + side + tag, middle) if upstream else (middle + goods, x - tag)
            start, end = (y, centers[good]) if upstream else (centers[good], y)
            mid = (a + b) // 2
            parts.append(f'<path d="M{a} {start} C{mid} {start} {mid} {end} {b-9} {end}" '
                         f'fill="none" stroke="{color}" stroke-width="2"/>'
                         f'<path d="M{b} {end} l-10 -5 v10 Z" fill="{color}"/>')
            text(a - tag // 2 if upstream else b + tag // 2, y, qty, color, weight=650)
    return "".join(parts) + "</svg>"
