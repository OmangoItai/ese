"""小型社会 small@1，生成器 v1 的基准条件与参数依据。

只用模型假设，未按历史数据校准。基准种子 42，数量和金额精度 2，利率
精度 6。两户各 3 人，农场与面包坊各需 3 人，检验劳动力恰好够用时的
并发开工。每 5 轮为一个周期，每企开工一倍，生产 3 轮，交付 1 轮。
跨 6 个周期跟踪投入、补货及最终使用，排程不写入初始世界。

数量单位为各商品的标准份。12 份小麦加工出 6 份面包，特意保留 2:1
换算。每户每周期消费 3 份面包。企业只预存一批原料，以检出迟到的补货。
金额为虚拟货币。每人每轮工资 2，完整周期每户收入 30，首轮入职到第 5
轮只计 4 轮。农场产值覆盖工资，面包坊产值覆盖料款和工资，故每份小麦
定价 30/12，面包定价 60/6。两企各备一周期成本，家庭存款可垫两期消费，
银行储备一周期工资，政府零余额。无初始债务、税收或政府采购。
"""
from .industry_checks import Capacity, FinalUse, Start
from .plan import U64, _uint
from .templates import Parameter


def _checks(plan, first_wheat_arrival):
    # Resolve keys after inheritance and overrides. Keep the production plan
    # fixed when changing the household count or removing a supplier.
    goods = {g.key: g.good_id for g in plan.goods}
    recipes = {r.key: r.recipe_id for r in plan.recipes}
    wheat, bread = goods["wheat"], goods["bread"]
    grow, bake = recipes["grow"], recipes["bake"]
    unit = 10 ** plan.precision
    homes = sum(b.count for b in plan.batches if b.kind == "Household")
    _uint(first_wheat_arrival, "first_wheat_arrival", U64, 5)
    events = []
    for tick in range(1, 31, 5):
        arrival = tick + 4
        events.extend((
            Start(tick, grow, 1, {wheat: first_wheat_arrival if tick == 1 else arrival}),
            Start(tick, bake, 1, {bread: arrival}),
            FinalUse(arrival, bread, 3 * homes * unit),
        ))
    return dict(period=(1, 31), schedule=tuple(events),
                capacity={grow: Capacity(1, 6), bake: Capacity(1, 6)},
                targets={wheat: 72 * unit, bread: 36 * unit},
                closing_on_hand={wheat: 12 * unit, bread: 0})


def register(catalog):
    catalog.register("small", 1, dict(
        pay_period=5, tax_ratio=(0, 1), initial_mi={"wheat": "2.5", "bread": 10},
        bank=dict(money=60, stock={}), government=dict(money=0, stock={}),
        goods={"wheat": dict(name="小麦", delivery=1), "bread": dict(name="面包", delivery=1)},
        recipes={
            "grow": dict(inputs={}, outputs={"wheat": 12}, workers=3, duration=3),
            "bake": dict(inputs={"wheat": 12}, outputs={"bread": 6}, workers=3, duration=3),
        },
        industries={"farming": dict(products=["wheat"]), "baking": dict(products=["bread"])},
        households=2, first_wheat_arrival=5,
        batches={
            "households": dict(kind="Household", count=Parameter("households"),
                               people_per_household=3, money=60),
            "S01": dict(kind="Enterprise", count=1, industry="farming", wage=2, money=30),
            "S02": dict(kind="Enterprise", count=1, industry="baking", wage=2, money=60,
                        stock={"wheat": 12}),
        },
        industry_checks=dict(_scenario=(_checks, Parameter("first_wheat_arrival"))),
    ), aliases=("小型社会", "Small Society"), default=True)
