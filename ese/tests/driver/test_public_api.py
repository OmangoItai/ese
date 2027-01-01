from ese_fixtures.market_fixture import sample_market
import ese_kernel as k
from driver.ese_driver import run


def test_mounted_strategy_priority_and_replacement(make):
    seen = {}
    def choose(label):
        def decide(c, plan):
            seen[c.self_["entity_id"]] = label
            return plan, 1
        return decide
    r = make(priority={1: 20, 2: 10},
             decide=dict(default=choose("all"), labels={1:choose("wide"), 2:choose("narrow")}))
    r.step()
    assert seen[3] == "wide" and seen[4] == "wide" and seen[5] == "all"
    r.mount(dict(market=sample_market, decide=dict(entities={3:choose("self")}, labels={2:choose("narrow")})), "2", schedule="inherit")
    r.step()
    assert seen[3] == "self" and r.tick == 3


def test_world_file_and_user_surface(make,tmp_path):
    path = str(tmp_path/"world.bin")
    wb = k.WorldBuilder(6)
    wb.add_good(71,[4],2)
    wb.set_holding(3,71,20)
    wb.set_money(4,200)
    wb.configure(1, 2, {}, 0, {}, {e: ([], 0) for e in range(3, 6)}, {}, 0, 6, 1, (0, 1), {71: 1},
                 ["Sink", "Bank", "Government"] + ["Enterprise"] * 3)
    wb.write(path)
    result = run(world=dict(path=path), strategies=make().policy.functions,
                 ticks=4, seed=5, check=True, log=tmp_path/"log", mode="market", runtime="hot")
    assert result["replay_match"] is True
    assert result["seed"] == 5 and result["ticks"] == 4

def test_experiment_with_tax_and_delayed_delivery(make,tmp_path):
    from driver.tick_runner import Listing, RegulateDecl
    import json

    def trade(c, plan):
        e = c.self_["entity_id"]
        if c.t != 2 or e not in (3,4):
            return plan, 1
        plan.goods_orders[c.t].append(Listing(71,10,15,15,6,**{"seller_id" if e==3 else "buyer_id":e}))
        return plan, 1

    strategies = dict(make().policy.functions, decide=trade, regulate=lambda c: RegulateDecl((1,10)))
    world = dict(initial_mi={71: 1}, household_count=0, households={}, recipes={}, precision=0, rate_precision=6, pay_period=1,
                 entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 3,
                 enterprises={e: ([], 0) for e in range(3, 6)},
                 tax_ratio=(0, 1), labels={}, n_entities=6,goods=[(71,[],2)],bank_id=1,government_id=2,
                 holdings=[(3,71,20),(4,0,200)])
    path = tmp_path/"tax.jsonl"
    report = run(seed=12, ticks=4, world=world, strategies=strategies, log=path, check=True, mode="market", runtime="hot")
    assert report["replay_match"] is True
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [(r["tick"],r["qty"]) for r in rows if r["kind"]=="t4_tax"] == [(2,15)]
    assert any(r["tick"]==4 and r["qty"]==135 and r["dst"]==[3,"hold"] for r in rows)
