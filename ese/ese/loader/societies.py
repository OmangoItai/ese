"""农业、工业和现代工业社会，发布版本 1，生成器 v1。

基准使用 seed=42、precision=2、rate_precision=6。表中各行是一家企业
开工一倍的标准份、人数与虚拟货币金额。参数是可复算的实验假设，未经
历史数据校准。土地、矿藏和风力通过每批企业数和单位产能体现。农具和
备件是一周期的耗用量，电能包可储运，家电等按周期换新量折算。

每户 3 人，每人每轮工资 2，完整 5 轮工资 30，等于一户的消费篮子。
第 1 轮入职到第 5 轮仅计 4 轮。存款 60 可垫两期消费，银行预留一期
工资，政府余额和交易税为零。单企现金按料款加完整周期工资确定，等于
按初始单价核算的产值。原料只存一批，让第二次开工暴露首批补货不足。
排程和最终使用只供 Loader 核对。规格见 ese/docs/design/loader/loader-templates.md。
"""
from collections import Counter
from typing import NamedTuple

from .industry_checks import Capacity, FinalUse, Start
from .plan import U64, _uint
from .templates import Parameter


class _Path(NamedTuple):
    key: str
    industry: str
    firms: int
    inputs: dict[str, int]
    product: str
    output: int
    workers: int
    price: int | str
    cash: int
    first_starts: str | None = None
    first_arrival: str | None = None


# 两种作物分批用地，农具共同供给，碾米和纺织分开核对。
_AGRARIAN = (
    _Path("A01", "林业", 2, {}, "原木", 60, 6, 1, 60),
    _Path("A02", "农具制造", 1, {"原木": 120}, "农具", 48, 12, 5, 240),
    _Path("A03", "种植", 10, {"农具": 4}, "稻谷", 40, 16, "4.5", 180,
          first_starts="first_paddy_starts"),
    _Path("A04", "种植", 2, {"农具": 4}, "棉花", 50, 13, 3, 150),
    _Path("A05", "碾米", 4, {"稻谷": 100}, "大米", 75, 15, 8, 600),
    _Path("A06", "纺织", 1, {"棉花": 100}, "棉布", 100, 30, 6, 600),
)

# 钢材分供机械和日用品。备件回到能源等上游，依靠一批期初备料启动。
_INDUSTRIAL = (
    _Path("I01", "能源", 10, {"备件": 10}, "燃料", 400, 30, 1, 400),
    _Path("I02", "采矿", 5, {"备件": 10, "燃料": 50}, "铁矿", 150, 15, 2, 300),
    _Path("I03", "冶金", 5, {"铁矿": 150, "燃料": 100, "备件": 10}, "钢材", 150, 25, 5, 750,
          first_arrival="first_steel_arrival"),
    _Path("I04", "机械", 10, {"钢材": 30, "燃料": 100}, "备件", 55, 30, 10, 550),
    _Path("I05", "农业", 20, {"备件": 5, "燃料": 30}, "粮食", 180, 28, 2, 360),
    _Path("I06", "农业", 10, {"备件": 5, "燃料": 30}, "棉花", 120, 28, 3, 360),
    _Path("I07", "食品", 20, {"粮食": 180, "备件": 5, "燃料": 30}, "食品", 150, 31, 5, 750),
    _Path("I08", "纺织", 10, {"棉花": 120, "备件": 5, "燃料": 30}, "纺织品", 100, 26, 7, 700),
    _Path("I09", "日用品", 10, {"钢材": 45, "备件": 5, "燃料": 45}, "日用品", 100, 48, 8, 800),
)

# D02 燃气、D03 风力分别供应 2/3 和 1/3 的电能包，不互相代产。
_MODERN = (
    _Path("D01", "采气", 25, {"备件": 60, "钢材": 40, "电能包": 80}, "天然气", 1320, 104, 1, 1320),
    _Path("D02", "发电", 50, {"天然气": 480, "备件": 50}, "电能包", 1000, 42, 1, 1000),
    _Path("D03", "发电", 25, {"备件": 200}, "电能包", 1000, 60, 1, 1000,
          first_arrival="first_wind_arrival"),
    _Path("D04", "采油", 25, {"备件": 60, "钢材": 40, "电能包": 80}, "原油", 480, 20, 1, 480),
    _Path("D05", "炼油", 20, {"原油": 600, "电能包": 100, "备件": 25}, "原料油", 450, 15, 2, 900),
    _Path("D06", "铁矿采选", 25, {"备件": 80, "电能包": 80}, "铁矿", 400, 16, 1, 400),
    _Path("D07", "炼钢", 25, {"铁矿": 400, "电能包": 200, "备件": 40}, "钢材", 560, 44, 2, 1120),
    _Path("D08", "铜矿采选", 20, {"备件": 50, "电能包": 100}, "铜矿", 400, 20, 1, 400),
    _Path("D09", "炼铜", 20, {"铜矿": 400, "电能包": 200, "备件": 25}, "铜材", 375, 10, 2, 750),
    _Path("D10", "砂矿采选", 10, {"备件": 50, "电能包": 100}, "石英砂", 700, 50, 1, 700),
    _Path("D11", "玻璃", 25, {"石英砂": 200, "电能包": 160, "备件": 20}, "玻璃", 280, 16, 2, 560),
    _Path("D12", "硅材料", 10, {"石英砂": 200, "试剂": 100, "电能包": 200}, "硅片", 400, 20, 2, 800),
    _Path("D13", "芯片制造", 20, {"硅片": 200, "试剂": 50, "电能包": 150}, "芯片", 200, 15, 4, 800),
    _Path("D14", "电子装配", 25, {"芯片": 160, "铜材": 80, "塑料": 80, "电能包": 80},
          "电路板", 300, 16, 4, 1200),
    _Path("D15", "机械", 50, {"钢材": 140, "铜材": 60, "电能包": 120}, "备件", 490, 46, 2, 980),
    _Path("D16", "基础化工", 20, {"原料油": 200, "天然气": 150, "电能包": 100}, "试剂", 500, 35, 2, 1000),
    _Path("D17", "塑料", 25, {"原料油": 200, "试剂": 40, "电能包": 80}, "塑料", 360, 16, 2, 720),
    _Path("D18", "化肥", 20, {"天然气": 300, "电能包": 100, "备件": 25}, "化肥", 375, 30, 2, 750),
    _Path("D19", "粮食种植", 100, {"化肥": 60, "备件": 30, "电能包": 30}, "粮食", 640, 43, 1, 640),
    _Path("D20", "棉花种植", 25, {"化肥": 60, "备件": 40, "电能包": 40}, "棉花", 400, 16, 1, 400),
    _Path("D21", "纺纱", 25, {"棉花": 400, "电能包": 80, "备件": 20}, "棉纱", 320, 12, 2, 640),
    _Path("D22", "织造", 25, {"棉纱": 320, "电能包": 120, "备件": 20}, "布料", 480, 16, 2, 960),
    _Path("D23", "林业", 20, {"电能包": 50, "备件": 50}, "原木", 450, 30, 1, 450),
    _Path("D24", "制浆", 25, {"原木": 360, "试剂": 40, "电能包": 80}, "纸浆", 380, 24, 2, 760),
    _Path("D25", "包装", 20, {"纸浆": 225, "电能包": 100}, "纸箱", 425, 30, 2, 850),
    _Path("D26", "食品", 100, {"粮食": 640, "纸箱": 30, "电能包": 80, "备件": 10},
          "食品", 300, 40, 4, 1200),
    _Path("D27", "服装", 50, {"布料": 240, "纸箱": 20, "电能包": 40, "备件": 10},
          "成衣", 200, 22, 4, 800),
    _Path("D28", "日化", 40, {"试剂": 150, "塑料": 75, "纸箱": 25, "电能包": 50},
          "清洁剂", 250, 20, 3, 750),
    _Path("D29", "家电", 50, {"电路板": 150, "钢材": 60, "铜材": 50, "塑料": 80, "纸箱": 30, "电能包": 40},
          "家电", 200, 12, 6, 1200),
    _Path("D30", "生活用纸", 40, {"纸浆": 125, "纸箱": 25, "电能包": 50}, "生活用纸", 250, 15, 2, 500),
    _Path("D31", "餐具", 40, {"玻璃": 175, "钢材": 50, "纸箱": 25, "电能包": 50}, "餐具", 250, 20, 3, 750),
)


def _checks(plan, paths, basket, options):
    """Keep the published supply targets fixed. Demand follows the resolved households."""
    goods = {g.key: g.good_id for g in plan.goods}
    recipes = {r.key: r.recipe_id for r in plan.recipes}
    households = sum(b.count for b in plan.batches if b.kind == "Household")
    unit = 10 ** plan.precision
    starts = range(1, 31, 5)
    targets = Counter()
    closing = {goods[p.product]: 0 for p in paths}
    capacity = {}
    for p in paths:
        capacity[recipes[p.key]] = Capacity(p.firms, len(starts))
        targets[goods[p.product]] += p.output * p.firms * len(starts) * unit
        for good, qty in p.inputs.items():
            closing[goods[good]] += qty * p.firms * unit

    events = []
    for tick in starts:
        arrival = tick + 4
        for p in paths:
            count, due = p.firms, arrival
            if tick == 1 and p.first_starts:
                count = _uint(options[p.first_starts], p.first_starts, p.firms)
            if tick == 1 and p.first_arrival:
                due = _uint(options[p.first_arrival], p.first_arrival, U64, arrival)
            if count:
                events.append(Start(tick, recipes[p.key], count, {goods[p.product]: due}))
        events.extend(FinalUse(arrival, goods[g], qty * households * unit)
                      for g, qty in basket.items())
    return dict(period=(1, 31), schedule=tuple(events), capacity=capacity,
                recipe_batches={p.key: p.key for p in paths},
                targets=dict(targets), closing_on_hand=closing)


def _declaration(paths, households, basket):
    prices, recipes, industries = {}, {}, {}
    options = {}
    batches = {"households": dict(kind="Household", count=Parameter("households"),
                                  people_per_household=3, money=60)}
    for p in paths:
        if p.first_starts:
            options[p.first_starts] = p.firms
        if p.first_arrival:
            options[p.first_arrival] = 5
        prices[p.product] = p.price
        recipes[p.key] = dict(inputs=p.inputs, outputs={p.product: p.output},
                              workers=p.workers, duration=3)
        products = industries.setdefault(p.industry, dict(products=[]))["products"]
        if p.product not in products:
            products.append(p.product)
        batches[p.key] = dict(kind="Enterprise", count=p.firms, industry=p.industry,
                              products=[p.product], wage=2, money=p.cash, stock=p.inputs)
    scenario = (_checks, paths, basket, {key: Parameter(key) for key in options})
    return dict(pay_period=5, tax_ratio=(0, 1), initial_mi=prices,
                bank=dict(money=households * 30, stock={}), government=dict(money=0, stock={}),
                goods={key: dict(name=key, delivery=1) for key in prices},
                recipes=recipes, industries=industries, households=households, batches=batches,
                industry_checks=dict(_scenario=scenario), **options)


def register(catalog):
    catalog.register("agrarian", 1, _declaration(
        _AGRARIAN, 100, {"大米": 3, "棉布": 1},
    ), aliases=("农业社会", "Agrarian Society"), default=True)
    catalog.register("industrial", 1, _declaration(
        _INDUSTRIAL, 1_000, {"食品": 3, "纺织品": 1, "日用品": 1},
    ), aliases=("工业社会", "Industrial Society"), default=True)
    catalog.register("modern-industrial", 1, _declaration(
        _MODERN, 10_000, {"食品": 3, "成衣": 1, "清洁剂": 1, "家电": 1, "生活用纸": 1, "餐具": 1},
    ), aliases=("现代工业社会", "Modern Industrial Society"), default=True)
