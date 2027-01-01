"""在有效期内读取市场行情。"""
from types import SimpleNamespace


BOOK = ("demand", "supply", "unfilled_demand", "unfilled_supply")
COMMON = ("volume", "trades", *BOOK)
GOODS = (*COMMON, "price_avg", "price_high", "price_low", "turnover")
LOANS = (*COMMON, "rate_avg", "rate_high", "rate_low", "duration_avg",
         "due_amount", "default_amount", "defaults")
LABOR = (*COMMON, "wage_avg", "wage_high", "wage_low", "layoffs")


def read(mi, good):
    # 只取值，离开策略后不再使用通道句柄。
    def copy(row, names):
        return SimpleNamespace(**{name: getattr(row, name) for name in names})

    return (copy(mi.goods[good], GOODS), copy(mi.loans, LOANS), copy(mi.labor, LABOR))


def book(row):
    return tuple(getattr(row, key) for key in BOOK)


def prices(row):
    return row.volume, row.trades, row.turnover, row.price_avg, row.price_low, row.price_high
