"""uv run --no-project --with gmpy2==2.3.2 python tools/checks/check_loader_math.py

Reproduce the compact fixture with --write, or check a larger independent
MPFR corpus without adding a numerical dependency to the simulator.
"""
import argparse
from math import isfinite
import os
from pathlib import Path
from random import Random
import struct
import subprocess
from tempfile import TemporaryDirectory

import gmpy2 as mp

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "ese/kernel/src/loader/mpfr.txt"


def bits(v):
    return struct.pack(">d", v).hex()


def value(n):
    return struct.unpack(">d", n.to_bytes(8, "big"))[0]


def vectors(n):
    assert mp.mpfr_version() == "MPFR 4.2.2", mp.mpfr_version()
    # ieee(64) sets RNDN, 53 significant bits, emin=-1073, emax=1024,
    # and subnormalization after each operation.
    with mp.context(mp.ieee(64)) as ctx:
        assert ctx.precision == 53 and ctx.subnormalize and ctx.round == mp.RoundToNearest
        rng = Random(243)
        edge = [value(i) for i in (1, 2, 3, (1 << 52) - 1, 1 << 52, (1 << 52) + 1,
                                   0x3fefffffffffffff, 0x3ff0000000000001, 0x7fefffffffffffff)]
        exp_edge = [-746., -745.1332191019411, -744.44, -709., -0., value(1),
                    0.1, 709., 709.782712893384]
        for i in range(n):
            a = edge[i] if i < len(edge) else value(rng.randrange(1, 0x7ff0000000000000))
            b = value(rng.randrange(1, 0x7ff0000000000000)) * (-1 if i % 2 else 1)
            t = exp_edge[i] if i < len(exp_edge) else rng.uniform(-747., 709.7827)
            x, y = mp.mpfr(a), mp.mpfr(b)
            for op, left, right, result in (
                ("ln", a, 0, mp.log(x)), ("sqrt", a, 0, mp.sqrt(x)),
                ("exp", t, 0, mp.exp(mp.mpfr(t))), ("Add", a, b, x + y),
                ("Sub", a, b, x - y), ("Mul", a, b, x * y), ("Div", a, b, x / y),
            ):
                expected = bits(result) if isfinite(result) else "overflow"
                yield f"{op} {bits(left)} {bits(right)} {expected}\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    compact = "".join(vectors(12))
    if args.write:
        FIXTURE.write_text(compact, encoding="ascii", newline="\n")
    else:
        assert compact == FIXTURE.read_text(encoding="ascii")
        with TemporaryDirectory() as folder:
            file = Path(folder) / "mpfr.txt"
            rows = list(vectors(1024))
            file.write_text("".join(rows), encoding="ascii")
            print(mp.mpfr_version(), len(rows), "operations", flush=True)
            subprocess.run(["cargo", "test", "--locked", "--manifest-path", "ese/kernel/Cargo.toml",
                            "--lib", "loader::reference::mpfr", "--", "--nocapture"],
                           env=dict(os.environ, ESE_MPFR_VECTORS=str(file)), cwd=ROOT, check=True)
