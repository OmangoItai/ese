"""Recompute the tables and SVGs in the M8 report. Read-only unless --write or --html."""
import argparse
from collections import Counter
from fractions import Fraction
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "ese"))
from ese.loader import World
from ese.loader.analysis_view import number
from ese.loader.cashflow import Payroll, Trade, cash_flow
from ese.loader.industry_checks import Scale, meets_benchmark

REPORT = HERE / "README.md"
# Published scales from loader-templates §§2–6, with extra sensitivity points.
CASES = {
    "small": ("小型", 2, 2, "小麦", "first_wheat_arrival", (5, 6, 7)),
    "agrarian": ("农业", 100, 20, "稻谷", "first_paddy_starts", (10, 9, 8)),
    "industrial": ("工业", 1000, 100, "钢材", "first_steel_arrival", (5, 6, 7)),
    "modern-industrial": ("现代工业", 10000, 1000, "电能包", "first_wind_arrival", (5, 6, 7)),
}


def analyze(key, **changes):
    world = World.preset(key, version=1, seed=42, precision=2, rate_precision=6, **changes)
    built = world.build()
    a = world.analyze()
    if (a.source != "generated" or a.fingerprint != built.fingerprint or a.missing
            or a.period != (1, 31) or a.template != (key, 1)):
        raise ValueError(f"{key}: incomplete or unexpected data ({a.missing})")
    return a


def table(headings, rows):
    def cell(value):
        if isinstance(value, str):
            return value
        return f"{int(value):,}" if value == int(value) else number(value)

    def row(fields):
        return "| " + " | ".join(map(cell, fields)) + " |"

    return "\n".join([row(headings), row(["---"] + ["---:"] * (len(headings) - 1)),
                      *(row(fields) for fields in rows)])


def accounts(a):
    return table(["商品", "初始价", "期初", "完工", "中间消耗", "最终使用", "期末在手"],
                 [(r.name, a.initial_mi[g].value, r.opening.value, r.produced, r.consumed,
                   r.final_use, r.on_hand) for g, r in a.input_output.items()])


def max_share(a):
    # Aggregate the two electricity paths by their planned output mix.
    costs = Counter()
    for path in a.paths.values():
        g, = path.outputs
        costs[g] += path.starts * sum(q * a.initial_mi[i].value for i, q in path.inputs.items())
    rate, product = max((costs[g] / (r.produced * a.initial_mi[g].value), r.name)
                        for g, r in a.input_output.items())
    return f"{product} {rate}"


def contrasts(key, base):
    label, homes, _, good, param, values = CASES[key]
    g = next(i for i, row in base.input_output.items() if row.name == good)
    rows = []
    for n in values:
        a = base if n == values[0] else analyze(key, **{param: n})
        if a.fingerprint != base.fingerprint:
            raise ValueError(f"{key}: changing the schedule changed the initial world")
        low = min(q for t, i, q in a.industry.inventory if t == 6 and i == g)
        r = a.input_output[g]
        rows.append((f"{label} · {good}", n, max(0, Fraction(-low, 10 ** a.precision)),
                     r.on_hand, r.balance_error))
    shifts = []
    for delta in (-1, 1):
        a = analyze(key, households=homes + delta)
        balance = sum(r.balance_error * a.initial_mi[i].value for i, r in a.input_output.items())
        shifts.extend([a.industry.labor_gap, balance])
    return rows, (label, *shifts)


def wheat_prices(base):
    """Use the small-world batch and payment order from ese/docs/loader.md, in hundredths."""
    rows = []
    for price in ("2.5", "3", "3.01"):
        a = base if price == "2.5" else analyze("small", initial_mi={"wheat": price})
        if a.input_output != base.input_output or a.money != base.money or a.industry != base.industry:
            raise ValueError("The wheat price contrast must preserve quantities, cash and timing")
        unit = 10 ** a.precision
        p = a.initial_mi[2].value
        bake = a.paths[1]
        events = (Trade(4, "purchase", 2, int(bake.inputs[2] * unit), int(p * unit)),
                  Payroll(5, 3, 4),
                  Trade(5, "sale", 3, int(bake.outputs[3] * unit), int(a.initial_mi[3].value * unit)))
        cash = cash_flow(events, period=(1, 6), goods=(2, 3), wage=int(a.wages.value * unit),
                         money=60 * unit, precision=a.precision, tax_ratio=(0, 1))
        rows.append((number(p), a.totals["gross_output"].value, a.totals["intermediate"].value,
                     a.totals["final_use"].value, Fraction(cash.required, unit), Fraction(cash.gap, unit)))
    return table(["小麦单价", "六批总产值", "六批中间投入", "六批最终使用", "首批所需现金", "回款前缺口"], rows)


def comparison(bars):
    """Stack real-valued planning amounts per household on a common linear scale."""
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="930" height="330" viewBox="0 0 930 330" '
        'role="img" font-family="system-ui, Microsoft YaHei, sans-serif" fill="#14343d" font-size="17">',
        '<title>每户每周期计划总产值的构成</title>',
        '<desc>按初始价格计值。每条从左到右为增加值和中间投入，右端为两者合计。</desc>',
        '<rect width="930" height="330" fill="#f3f7f8" rx="12"/>',
        '<text x="26" y="43" font-weight="700" font-size="21">户均计划产值 · 每五轮</text>',
        '<text x="902" y="43" text-anchor="end">单位　虚拟货币</text>',
        '<rect x="137" y="68" width="20" height="14" fill="#08796b"/>',
        '<text x="166" y="81">增加值</text>',
        '<rect x="382" y="68" width="20" height="14" fill="#275dcc"/>',
        '<text x="411" y="81">中间投入</text>',
        '<text x="902" y="81" text-anchor="end">总产值</text>',
    ]
    scale = 660 / max(total for _, total, _ in bars)
    for i, (label, total, materials) in enumerate(bars):
        y = 123 + 55 * i
        parts.append(f'<text x="106" y="{y + 6}" text-anchor="end">{label}</text>')
        x = 137
        for value, color in ((total - materials, "#08796b"), (materials, "#275dcc")):
            width = value * scale
            parts.append(f'<rect x="{x:.2f}" y="{y - 18}" width="{width:.2f}" height="36" fill="{color}"/>')
            parts.append(f'<text x="{x + width / 2:.2f}" y="{y + 6}" fill="white" '
                         f'text-anchor="middle">{number(value)}</text>')
            x += width
        parts.append(f'<text x="902" y="{y + 6}" text-anchor="end" font-weight="700">{number(total)}</text>')
    return "\n".join([*parts, "</svg>", ""])


def generate(html):
    blocks, files = {}, {}
    scale, cash, flows = [], [], []
    shocks, sizes, bars = [], [], []
    for key, (name, homes, firms, *_) in CASES.items():
        a = analyze(key)
        actual = Scale(a.seed, a.scale["households"].value, a.scale["enterprises"].value)
        if (not meets_benchmark(a.industry, Scale(42, homes, firms), actual)
                or any(r.in_transit != 0 or r.on_hand != r.opening.value for r in a.input_output.values())
                or any(p.starts != p.completions for p in a.paths.values())):
            raise ValueError(f"{key}: benchmark failed")
        sectors = {sector for p in a.paths.values() for sector in p.industries}
        scale.append((f"[{name}](figures/{key}.svg)", actual.households, a.scale["population"].value,
                      actual.enterprises, len(sectors), len(a.input_output), len(a.paths), a.totals["labor_peak"].value))
        # All firms in these presets offer the same wage and all workers are hired.
        wages = a.wages.value * a.totals["labor_peak"].value
        cash.append((name, *(a.money[k].value for k in ("Household", "Enterprise", "Bank", "Government")),
                     a.totals["cash"].value, wages * 4, wages * 5))
        gross, mid, final = (a.totals[k].value for k in ("gross_output", "intermediate", "final_use"))
        flows.append((name, gross, mid, final, f"{mid / gross:.2%}", max_share(a)))
        bars.append((name, gross / (6 * homes), mid / (6 * homes)))
        rows, size = contrasts(key, a)
        shocks.extend(rows)
        sizes.append(size)
        blocks[key] = accounts(a)
        if key == "small":
            blocks["prices"] = wheat_prices(a)
        files[HERE / f"figures/{key}.svg"] = a.network_svg()
        if html:
            files[ROOT / f"reports/M8/{key}.html"] = a.to_html()

    blocks["scale"] = table(["产业图", "户", "人", "企业", "产业", "商品", "配方", "用工峰值"], scale)
    blocks["cash"] = table(["社会", "家庭", "企业", "银行", "政府", "现金合计", "首笔应付", "完整周期工资"], cash)
    blocks["flows"] = table(["社会", "总产值", "中间投入", "最终使用", "中间投入占比", "最高单品料款率"], flows)
    blocks["shocks"] = table(["社会与商品", "参数值", "第 6 轮缺口", "期末在手", "相对目标差额"], shocks)
    blocks["sizes"] = table(["社会", "少一户缺工", "少一户库存差额", "多一户缺工", "多一户库存差额"], sizes)
    files[HERE / "figures/per-household.svg"] = comparison(bars)
    text = REPORT.read_text(encoding="utf-8")
    for key, content in blocks.items():
        begin, end = f"<!-- M8 {key} -->", f"<!-- /M8 {key} -->"
        if text.count(begin) != 1 or text.count(end) != 1 or text.index(begin) >= text.index(end):
            raise ValueError(f"Missing or ambiguous table: {key}")
        text = text[:text.index(begin) + len(begin)] + "\n\n" + content + "\n\n" + text[text.index(end):]
    files[REPORT] = text
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="refresh the marked tables and SVGs")
    parser.add_argument("--html", action="store_true", help="also export M7 charts to reports/M8")
    args = parser.parse_args()
    stale = []
    for path, content in generate(args.html).items():
        if path.exists() and path.read_text(encoding="utf-8") == content:
            continue
        if args.write or path.suffix == ".html":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
        else:
            stale.append(str(path.relative_to(ROOT)))
    if stale:
        sys.exit("Stale M8 data: " + ", ".join(stale))
    print("M8: tables and charts match the four official templates.")


if __name__ == "__main__":
    main()
