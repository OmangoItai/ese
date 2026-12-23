"""按 tick 追加账务变动，按字节偏移重放。"""
import json
from pathlib import Path

from ese_kernel import STATE_NAMES

if __package__:
    from .snapshot_reader import ledger
else:
    from snapshot_reader import ledger


def append_moves(path, tick, moves, functions):
    with Path(path).open("a", encoding="utf8") as stream:
        for seq, (template, good, src, dst, qty) in enumerate(moves):
            kind = functions["kind"](template)
            row = dict(tick=tick, seq=seq, kind=kind, good_id=good,
                       src=src, dst=dst, qty=qty)
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def replay(path, initial, offset=0):
    """从起始快照和只追加的流水重建各格余额。"""
    balances = ledger(initial)
    with Path(path).open("rb") as stream:
        stream.seek(offset)
        previous = None
        for line in stream:
            row = json.loads(line)
            pos = row["tick"], row["seq"]
            if previous is not None and pos <= previous:
                raise ValueError("流水顺序错误")
            previous = pos
            qty = row["qty"]
            if type(qty) is not int or qty <= 0:
                raise ValueError("非法流水数量")
            if row["src"] is None and row["dst"] is None:
                raise ValueError("流水缺少账格")
            for field, delta in (("src", -qty), ("dst", qty)):
                if row[field] is None:
                    continue
                e, state = row[field]
                key = e, state, row["good_id"]
                value = balances.get(key, 0) + delta
                if value < 0 or state not in STATE_NAMES:
                    raise ValueError(f"流水与初值不符 {key}")
                if value:
                    balances[key] = value
                else:
                    balances.pop(key, None)
    return balances
