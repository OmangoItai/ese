"""Standalone, script-free economic tables and charts."""
from fractions import Fraction
from html import escape


def number(value):
    """Show terminating decimals exactly and leave recurring values as fractions."""
    if value is None:
        return ""
    value = Fraction(value)
    d = value.denominator
    places = 0
    while d > 1 and (d % 2 == 0 or d % 5 == 0):
        d //= 10 if d % 10 == 0 else 2 if d % 2 == 0 else 5
        places += 1
    return format(value, f".{places}f") if d == 1 else str(value)


def _metric(m):
    if m.status == "missing":
        return '<span aria-label="缺项"></span>'
    result = number(m.value)
    if m.status == "estimated":
        low, high = map(number, m.interval)
        result += (f'<small class="estimate">估算 · 样本 {m.sample_size} · 种子 {m.seed}'
                   f'<br>区间 [{low}, {high}]</small>')
    return result


def _accounts(report, source):
    lines = []
    for g, row in report.input_output.items():
        values = (row.produced, row.consumed, row.final_use, row.in_transit,
                  row.on_hand, row.closing_target, row.balance_error)
        cells = "".join(f"<td>{number(v)}</td>" for v in values)
        lines.append(f'<tr><th scope="row">G{g} · {escape(row.name)}</th>'
                     f'<td>{_metric(report.initial_mi[g])}</td><td>{_metric(row.opening)}</td>'
                     f'{cells}</tr>')
    if not lines:
        return "<p>没有登记一般商品。</p>"
    return f"""
    <p>初始单价与期初库存来自{source}。其余各列按排程计算，数量均以本行商品的份数计，单价为货币/份。</p>
    <div class="scroll"><table>
    <thead><tr><th>商品</th><th>初始单价</th><th>期初库存</th><th>计划产出</th>
    <th>中间消耗</th><th>最终使用</th><th>期末在途</th><th>期末在手</th>
    <th>在手目标</th><th>差额</th></tr></thead>
    <tbody>{''.join(lines)}</tbody></table></div>
    <p>期末在手 = 期初库存 + 期内完工产出 − 中间消耗 − 最终使用 − 期末在途。差额为期末在手减去目标。</p>"""


def _bars(rows):
    maximum = max((v for _, v, _ in rows if v is not None), default=0)
    bars = []
    for name, value, label in rows:
        width = 100 * value / maximum if maximum and value is not None else 0
        bar = (f'<div class="track"><i style="width:{width:.3f}%"></i></div>'
               if value is not None else '<div></div>')
        bars.append(f'<div class="bar"><span>{name}</span>{bar}<b>{label}</b></div>')
    return "".join(bars)


def _charts(report, source):
    kinds = {"Household": "家庭", "Enterprise": "企业", "Bank": "银行", "Government": "政府"}
    cash = _bars([(name, report.money[k].value, _metric(report.money[k])) for k, name in kinds.items()])
    totals = report.totals
    fields = (("gross_output", "总产值"), ("intermediate", "中间投入"), ("final_use", "最终使用"))
    flows = _bars([(name, totals[k].value, _metric(totals[k])) for k, name in fields])
    if totals["gross_output"].status == "missing":
        flows = "<p>缺少统计期或排程，未计算期间金额。</p>"
    return f"""
    <div class="charts">
    <div><h3>期初现金分布</h3><p>{source} · 货币</p>{cash}</div>
    <div><h3>期间计划金额</h3><p>按初始单价计值 · 货币</p>{flows}</div>
    </div>"""


def _checks(report):
    checks = report.industry
    if checks is None:
        return "<p>产业检查未执行，未提供基准排程。</p>"
    scale = 10 ** report.precision
    issues = []
    for g in checks.unserved_inputs or ():
        issues.append(f"G{g} · {escape(report.input_output[g].name)} 没有候选供应企业")
    for r, n in checks.over_capacity or ():
        issues.append(f"R{r} 计划开工超出产能 {n} 倍")
    for output in checks.outputs or ():
        if output.gap:
            issues.append(f"G{output.good_id} 目标产量缺口 {number(Fraction(output.gap, scale))} 份")
    for t, g, qty in checks.inventory or ():
        if qty is not None and qty < 0:
            issues.append(f"第 {t} 轮 · G{g} · {escape(report.input_output[g].name)} "
                          f"缺 {number(Fraction(-qty, scale))} 份")
    if checks.labor_gap:
        issues.append(f"并发用工峰值缺口 {checks.labor_gap} 人")
    notice = "".join(f'<li>{text}</li>' for text in issues)
    result = f'<ul class="warn">{notice}</ul>' if notice else ""
    if checks.labor:
        bars = []
        maximum = report.totals["labor_peak"].value
        for tick, peak, _ in checks.labor:
            h = 100 * peak / maximum if maximum else 0
            bars.append(f'<div><b>{peak}</b><i style="height:{h:.3f}%"></i><span>{tick}</span></div>')
        result += f"""
        <h3>计划并发用工</h3><p>各事件轮次内的用工峰值（人） · 横轴为轮次，按事件等距排列</p>
        <div class="scroll"><div class="labor">{''.join(bars)}</div></div>"""
    return result


_STYLE = """
*{box-sizing:border-box}body{margin:0;color:#14343d;background:#f3f6f7;
font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1180px;margin:auto;padding:32px 24px}
header{border-top:4px solid #08796b;padding:22px 0 8px}
h1,h2,h3,p{margin:0}h1{font-size:30px}h2{font-size:20px}h3{font-size:16px}
p{margin:6px 0 14px;color:#49636b;font-size:14px;overflow-wrap:anywhere}
section{padding:22px 24px;margin:16px 0;background:white;border:1px solid #dde6e8;border-radius:12px}
section>:last-child{margin-bottom:0}.source{font-weight:650;color:#08796b}
.metrics,.charts{display:grid;gap:18px;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr))}
.charts{grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:36px;margin:24px 0}
.metrics>div{border-left:3px solid #cce7e2;padding-left:12px;overflow-wrap:anywhere}
.metrics b{display:block;font-size:24px}.metrics span{font-size:14px;color:#49636b}
.estimate{display:block;color:#8e5205;font-size:12px;font-weight:500;line-height:1.6}
.scroll{overflow:auto;margin:12px 0}svg{display:block;margin:auto}
table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right}
th,td{padding:11px 9px;border-bottom:1px solid #dde6e8}th:first-child{text-align:left}
thead{background:#eff5f5;font-size:14px}.warn{color:#903e0e;background:#fff4e6;padding:12px 18px;
list-style-position:inside;border-radius:6px;overflow-wrap:anywhere}
.bar{display:grid;grid-template-columns:4.5em minmax(32px,1fr) minmax(3em,auto);gap:12px;
margin:10px 0;align-items:center}.bar b{text-align:right;overflow-wrap:anywhere}
.track,i{display:block;height:12px;background:#edf2f3;border-radius:3px}
i{background:#08796b}.charts>div+div i{background:#275dcc}
.labor{display:flex;min-width:max-content;padding:32px 0 30px}
.labor>div{height:84px;display:flex;align-items:center;justify-content:end;flex-direction:column;
flex:1;min-width:46px;border-bottom:1px solid #a2b6bc;position:relative}
.labor i{width:22px;flex-shrink:0;border-radius:3px 3px 0 0}
.labor span{position:absolute;top:100%;color:#49636b}
@media(max-width:680px){main{padding:14px}section{padding:16px}.metrics{grid-template-columns:1fr 1fr}}
@media print{body{background:white}main{padding:0}.scroll{overflow:visible}svg{max-width:100%;height:auto}
section{break-inside:avoid}table{font-size:10px}th,td{padding:4px}}
"""


def render(report):
    source = "正式生成记录" if report.source == "generated" else "声明预览"
    title = "已加载世界" if report.loaded else "自建世界"
    if report.template:
        title = f"{escape(str(report.template[0]))}@{escape(str(report.template[1]))}"
    period = "统计期缺失" if report.period is None else f"统计期 [{report.period[0]}, {report.period[1]})"
    identity = f"修订 {report.revision}"
    if report.seed is not None:
        identity += f" · {'新增规则种子' if report.loaded else '生成种子'} {report.seed}"
    if report.fingerprint:
        identity += " · " + escape(report.fingerprint)
    metrics = [("家庭", report.scale["households"]), ("人口", report.scale["population"]),
               ("企业", report.scale["enterprises"]), ("期初现金", report.totals["cash"]),
               ("平均工资", report.wages), ("计划用工峰值", report.totals["labor_peak"])]
    cards = "".join(f"<div><span>{label} · {m.unit}</span><b>{_metric(m)}</b></div>"
                    for label, m in metrics)
    missing = ""
    if report.missing:
        missing = (f'<p class="warn">缺项 · {escape("、".join(report.missing))}。'
                   '缺少依据的数值留空，估算值不用于库存或用工缺口检查。</p>')
    sampling = ""
    if report.source == "preview":
        sampling = ("<p>估算区间由样本极值推算，不代表统计置信水平。"
                    "合计值的样本量为各抽样分项样本数之和。</p>")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · 经济分析</title><style>{_STYLE}</style></head>
<body><main>
<header><div class="source">ESE Loader　/　{source}</div>
<h1>{title} · 经济分析</h1><p>{period}　·　{identity}</p></header>
<section><div class="metrics">{cards}</div>{_charts(report, source)}{sampling}{missing}</section>
<section><h2>投入产出表</h2>{_accounts(report, source)}{_checks(report)}</section>
<section><h2>产业关系图</h2>
<p>箭头表示声明配方的商品流向，数字为开工一倍的份数。同一配方可在两侧出现。候选企业须能生产全部产出商品。开工和完工倍数取自计划，实际交易由运行时决定。</p>
<div class="scroll">{report.network_svg()}</div></section>
</main></body></html>"""
