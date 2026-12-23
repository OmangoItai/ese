"""集中读取内核存档，摘要始终针对原始快照字符串计算。"""
from hashlib import sha256
import json

from ese_kernel import STATE_NAMES


def labels(snapshot):
    return json.loads(snapshot)["labels"]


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
