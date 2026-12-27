"""把全年未治理排放量按排放发生的部门画成一根分段条。"""

from fractions import Fraction
from pathlib import Path


def render(directory: Path, emissions: tuple[Fraction, Fraction, Fraction]):
    farm, factory, total = emissions
    if min(farm, factory) < 0 or total <= 0 or farm + factory != total:
        raise ValueError("两部门排放量须非负，且相加等于正的排放总量")

    width = round(float(1056 * farm / total), 2)
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="234"
     viewBox="0 0 1120 234" role="img" fill="#14343d"
     font-family="system-ui, Microsoft YaHei, PingFang SC, sans-serif"
     style="font-variant-numeric:tabular-nums">
<title>农业和制造业的全年未治理排放量</title>
<desc>农业排放 {farm} 克，制造业排放 {factory} 克，合计 {total} 克。</desc>
<rect width="100%" height="100%" fill="#fff"/>
<g font-size="26" font-weight="700">
  <text x="32" y="42">农业和制造业的全年未治理排放量</text>
  <text x="1088" y="42" text-anchor="end">合计 {total} 克</text>
</g>
<text x="32" y="76" font-size="17" fill="#49636d">两部门排放同一种固体污染物。核算包括生产中间品的排放，不计家庭直接排放。</text>
<line x1="32" y1="98" x2="1088" y2="98" stroke="#dae4e7"/>
<g font-size="20" font-weight="700">
  <g fill="#08796b">
    <rect x="32" y="122" width="{width:.2f}" height="44"/>
    <text x="32" y="201">农业 {farm} 克（{farm / total:.1%}）</text>
  </g>
  <g fill="#bf4d23">
    <rect x="{32 + width:.2f}" y="122" width="{1056 - width:.2f}" height="44"/>
    <text x="1088" y="201" text-anchor="end">制造业 {factory} 克（{factory / total:.1%}）</text>
  </g>
</g>
</svg>
"""
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "emissions.svg").write_text(svg, encoding="utf-8", newline="\n")
