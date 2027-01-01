"""实验矩阵和记录格式。运行器与核对程序只共享输入和文件约定。"""
from dataclasses import dataclass
from fractions import Fraction


GROUPS = {"CCW": "ABC", "CW": "BCA", "CONV": "CAB"}
PRICES = {"P1": (200000000, 100000000, 100000000),
          "P2": (100000000, 150000000, 100000000),
          "P3": (100000000, 100000000, 125000000)}
PILOTS = ("probe-08", "probe-04", "probe-02", "auction-100", "auction-200")
SAMPLING = "Random(seed) per case, period/tick/id/A,B: getrandbits(64), randrange(-4,5)"
PARAMETERS = {
    "entities": {"sink": 0, "bank": 1, "government": 2, "population_per_household": 1},
    "decisions": {"label": "scarf", "label_id": 1, "priority": None, "mode": "each",
                  "interval": 1, "lifetime": 1, "rounding": "nearest-even"},
    "probe": {"units_per_bundle": [10, 10, 10], "utility_factor": 1, "cash": 0,
              "ticks_per_step": 2, "rk4_steps": [16, 32], "decimal_precision": 40},
    "auction": {"units_per_bundle": [10, 20, 400], "utility_factor": 40, "cash_price": 1,
                "quantity_grid": "0.01", "volume_rounding": "floor", "average_weight": "0.5",
                "shock_unit": "0.01", "reset": "endowments and orders", "carry": "prices and RNG"},
    "observations": {"trial_fraction": "0.1", "auction_window": 5, "min_valid": 3,
                     "min_segments": 7, "last_periods": 7, "interval_half_width": "3.5"},
}


@dataclass(frozen=True)
class Case:
    group: str
    run: str
    ticks: int
    periods: int = 1
    h: str = ""

    @property
    def mode(self):
        return "probe" if self.h else "auction"

    @property
    def key(self):
        return f"{self.mode}-{self.group}-{self.run}"

    @property
    def seed(self):
        return 42 if self.h else int(self.run)

    @property
    def prices(self):
        return PRICES[self.run] if self.h else (320000, 240000)

    @property
    def ids(self):
        return range(3, 6 if self.h else 18)

    @property
    def goods(self):
        return (2, 3, 4) if self.h else (2, 3, 0)

    def family(self, entity):
        return (entity - 3) // (1 if self.h else 5)

    def initial(self):
        unit = (10**9,) * 3 if self.h else (100000, 200000, 4000000)
        owners = GROUPS[self.group]
        return {e: tuple(x if owners[self.family(e)] == g else 0 for g, x in zip("ABC", unit))
                for e in self.ids}

    def directory(self, period):
        return f"{self.key}/{period:02d}"

    def inputs(self):
        return dict(case=self.key, mode=self.mode, group=self.group, run=self.run, seed=self.seed,
                    ticks=self.ticks, periods=self.periods, h=self.h, precision=8 if self.h else 4,
                    goods=list(self.goods), initial_mi=list(self.prices),
                    households=[dict(id=e, needs=("AB", "BC", "CA")[self.family(e)], abc=list(v))
                                for e, v in self.initial().items()])


def probes(h, starts):
    return [Case(group, run, int(80 / Fraction(h)), h=h) for group in GROUPS for run in starts]


def auctions(ticks, seeds):
    return [Case(group, str(seed), ticks, 15) for group in GROUPS for seed in seeds]


def matrix(batch):
    if batch == "formal":
        return probes("0.08", PRICES) + auctions(100, range(10))
    if batch in PILOTS:
        kind, number = batch.split("-")
        if kind == "probe":
            return probes("0." + number, ("P1",))
        return auctions(int(number), (100, 101))
    raise ValueError(f"未知批次 {batch}")


HEADERS = {
    "quotes": "case period tick household good_id a b c price target_num target_den net_num net_den "
              "arrival shock qty limit side order_id reason price_clip limit_clip",
    "reads": "case period tick good_id price_avg demand supply",
    "trades": "case period trade_id tick good_id seller buyer ask_order bid_order qty price payment "
              "log_file first_line fill_last settle_first last_line",
    "holdings": "case period household a b c utility_num utility_den next_a next_b clip_a clip_b",
    "probe": "case period tick good_id point phase time price demand supply net next_demand next_supply "
             "theory error",
}
