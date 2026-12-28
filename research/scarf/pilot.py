"""只按规格 §6.1 检查预实验。选择依据不含拍卖价格方向或效用。"""
import argparse
import csv
import json
from decimal import Decimal as D
from fractions import Fraction as F
from pathlib import Path

from .audit import equal, fields, verify


def bases(root):
    with (root / "probe.csv").open(encoding="utf-8", newline="") as stream:
        return {(r["case"], D(r["time"]), r["good_id"]): int(r["price"])
                for r in csv.DictReader(stream) if r["phase"] == "base"}


def write(path, rows):
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(rows[0])
        for row in rows:
            writer.writerow(fields(row.values()))


def evaluate(coarse, fine, auction, out):
    names = [json.loads((p / "manifest.json").read_bytes())["batch"] for p in (coarse, fine, auction)]
    if names[:2] not in (["probe-08", "probe-04"], ["probe-04", "probe-02"]) or names[2] not in (
            "auction-100", "auction-200"):
        raise ValueError("需要相邻两组步长及正式集外的拍卖预实验")
    a, b, markets = [verify(path) for path in (coarse, fine, auction)]
    x, y = bases(coarse), bases(fine)
    errors = []
    for left, right in zip(a, b, strict=True):
        case = left["case"]
        equal(case, right["case"], "共同初价")
        keys = [k for k in x if k[0] == case]
        equal(len(keys), left["ticks"] * 3 // 2, "共同基点")
        delta = D(max(abs(x[k] - y[k]) for k in keys)) / 10**8
        passed = (delta <= D("0.01") and left["numerical"]
                  and right["norm_drift"] <= D("0.001")
                  and (right["product_drift"] is None or right["product_drift"] <= D("0.001")))
        errors.append(dict(case=case, h=left["h"], fine_h=right["h"], points=len(keys)//3, gap=delta,
                           max_error=left["max_error"], norm_drift=left["norm_drift"],
                           product_drift=left["product_drift"], rk_gap=left["rk_gap"],
                           fine_error=right["max_error"], fine_norm_drift=right["norm_drift"],
                           fine_product_drift=right["product_drift"], fine_rk_gap=right["rk_gap"],
                           passed=int(passed)))
    activity = []
    for row in markets:
        def tail(g):
            volume = row[f"volume_{g}"]
            return F(row[f"late_{g}"], volume) if volume else None
        passed = row["valid"] >= 12 and max(tail("a"), tail("b")) <= F(1, 10)
        activity.append(dict(case=row["case"], ticks=row["ticks"], valid=row["valid"],
                             volume_a=row["volume_a"], late_a=row["late_a"], share_a=tail("a"),
                             volume_b=row["volume_b"], late_b=row["late_b"], share_b=tail("b"),
                             passed=int(passed)))
    out.mkdir(parents=True, exist_ok=False)
    write(out / "pilot-probe.csv", errors)
    write(out / "pilot-auction.csv", activity)
    with (auction / "periods.csv").open(encoding="utf-8", newline="") as file:
        data = [{k: v for k, v in row.items() if k in ("case", "period", "valid")
                 or k.startswith(("volume_", "first_", "last_", "late_", "missing_"))}
                for row in csv.DictReader(file)]
    write(out / "pilot-periods.csv", data)
    if not all(r["passed"] for r in errors + activity):
        raise ValueError("预实验未达标，按 §6.1 复核，保留本批次")
    print(f"通过 {len(errors)} 组共同基点与 {len(activity)} 场流动性检查，"
          f"h={a[0]['h']}，拍卖每期 {markets[0]['ticks']} 轮")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("coarse", "fine", "auction", "out"):
        parser.add_argument(name, type=Path)
    evaluate(**vars(parser.parse_args()))
