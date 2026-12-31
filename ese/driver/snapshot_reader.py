"""集中读取内核存档，摘要始终针对原始快照字符串计算。"""
from hashlib import sha256
import json

from ese_kernel import STATE_NAMES, WORLD_VERSION


def configuration(snapshot):
    state = json.loads(snapshot)
    if not isinstance(state, dict) or state.get("version") != WORLD_VERSION:
        raise ValueError("存档世界版本不一致")
    try:
        value = state["business"]["definition"]["labels"]
    except (KeyError, TypeError) as error:
        raise ValueError("存档缺少世界定义或主体标签") from error
    if not isinstance(value, dict) or any(not isinstance(tags, list) for tags in value.values()):
        raise ValueError("存档主体标签无效")
    mode = state.get("mode")
    if not isinstance(mode, str) or mode not in ("market", "allocate"):
        raise ValueError("存档 mode 须为 market 或 allocate")
    return value, mode


def labels(snapshot):
    return configuration(snapshot)[0]


def digest(snapshot):
    return sha256(snapshot.encode()).digest()


def ledger(snapshot):
    balances = {}
    for e, slots in enumerate(json.loads(snapshot)["ledger"]["rows"]):
        for slot in slots:
            for state, qty in zip(STATE_NAMES, slot["bal"]):
                if qty:
                    balances[e, state, slot["good_id"]] = qty
    return balances


def bankruptcy_report(snapshot):
    state = json.loads(snapshot)
    business = state["business"]
    inactive = {}
    for e in business["bankrupt"]:
        stock = {s["good_id"]: s["bal"][0] for s in state["ledger"]["rows"][e] if s["bal"][0]}
        inactive[e] = dict(cash=stock.pop(0, 0), inventory=stock,
                           outstanding=sum(d["outstanding"] for d in business["debts"].values()
                                           if d["debtor"] == e))
    return inactive
