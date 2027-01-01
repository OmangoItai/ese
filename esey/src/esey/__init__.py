"""在同一份世界声明上求解产业平衡或运行独立实验。"""

from ese import loader as _loader

from .experiment import Experiment

__all__ = ["Experiment", "World", "solve_industry"]

World = _loader.World


def solve_industry(world: World, *, period=None, opening=None, closing_on_hand=None,
                   final_demand=None, paths=None, units="actual"):
    """按当前声明求一个期间的产业平衡。库存与需求共用单位，默认输入实际量。"""
    model = _loader.industry_inputs(world, period=period, opening=opening,
                                    closing_on_hand=closing_on_hand, units=units)
    return _loader.solve_industry(model, final_demand=final_demand, paths=paths, units=units)
