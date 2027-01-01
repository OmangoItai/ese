"""R6.1 单场流式汇总。--progress 仅读取现场，不写报告。"""
import argparse
from html import escape
import json
from pathlib import Path


TRADES = ("goods_trades", "loan_trades", "labor_trades")
MEMORY = ("private_bytes", "working_set_bytes", "available_bytes")
FIELDS = ("elapsed_ns", *TRADES, *MEMORY)


def records(path):
    """仅接受以换行结束的完整记录，截断后不再解析。"""
    with path.open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                raise ValueError("truncated")
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("invalid_record")
            yield row


def accumulate(directory, progress):
    # 只保留首尾两条及至多 512 个等宽桶。满桶后两两合并，末桶可不满。
    bins, width = [], 1
    last = first = error = None
    timed = full = elapsed = 0
    totals = dict.fromkeys(TRADES, 0)
    extremes = {}
    try:
        for row in records(directory / "ticks.jsonl"):
            if type(row.get("tick")) is not int or row["tick"] != timed + 1:
                raise ValueError("non_contiguous_tick")
            if type(row.get("elapsed_ns")) is not int or row["elapsed_ns"] <= 0:
                raise ValueError("missing_timing")
            if row.get("cumulative_ns") != elapsed + row["elapsed_ns"]:
                raise ValueError("invalid_cumulative_ns")
            if type(row.get("full_load")) is not bool or any(
                type(row.get(k)) is not int or row[k] < 0 for k in FIELDS
            ):
                raise ValueError("incomplete_record")
            timed += 1
            elapsed += row["elapsed_ns"]
            if full == timed - 1 and row["full_load"]:
                full = timed
            first = first or row
            last = row
            for k in TRADES:
                totals[k] += row[k]
            for k in MEMORY:
                select = min if k == "available_bytes" else max
                extremes[k] = select(row[k], extremes.get(k, row[k]))
            if progress:
                continue
            if len(bins) == 512 and bins[-1][0] == width:
                bins = [[x + y for x, y in zip(a, b)] for a, b in zip(bins[::2], bins[1::2])]
                width *= 2
            if not bins or bins[-1][0] == width:
                bins.append([0] * (len(FIELDS) + 1))
            bins[-1][0] += 1
            for i, key in enumerate(FIELDS, 1):
                bins[-1][i] += row[key]
    except FileNotFoundError:
        error = "missing_ticks_file"
    except ValueError as exc:
        error = str(exc)
    return dict(
        last_timed_tick=timed, last_full_load_tick=full, cumulative_ns=elapsed,
        mean_elapsed_ns=elapsed / timed if timed else None, totals=totals,
        mean_per_s={k: v * 10**9 / elapsed for k, v in totals.items()} if elapsed else None,
        tick_error=error, first_tick=first, last_tick=last, tick_extremes=extremes,
    ), bins


def curves(summary, bins):
    """桶中心对应平均轮耗时、各市场总笔数除以桶耗时及平均内存。"""
    n = summary["last_timed_tick"]
    full = summary["last_full_load_tick"]
    title = (f'ESE R6.1　{summary["runtime"]}　{summary["N"]} 主体'
             f'　·　连续计时 {n} 轮　·　连续满载 {full} 轮')
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 820" '
        'font-family="Microsoft YaHei, sans-serif" font-size="14" fill="#163043">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="38" y="43" font-size="23" font-weight="bold">{escape(title)}</text>',
        f'<text x="38" y="72">{escape(str(summary["reason"]))}　·　'
        f'{"每桶至多 " + str(bins[0][0]) + " 轮，横轴为 tick" if bins else "没有连续、完整且有计时的记录"}</text>',
    ]
    rows = []
    end = 0
    for size, ns, goods, loans, labor, private, working, available in bins:
        end += size
        rows.append((end - (size - 1) / 2, ns / size / 1e6,
                     goods * 1e9 / ns, loans * 1e9 / ns, labor * 1e9 / ns,
                     private / size / 1e9, working / size / 1e9, available / size / 1e9))
    colors = ("#007575", "#d45b13", "#6251b4")
    panels = (("平均轮耗时（ms）", 1, ("耗时",)),
              ("吞吐量（笔 / 秒）", 2, ("商品", "借贷", "雇佣")),
              ("平均内存（GB）", 5, ("私有提交量", "工作集", "系统可用量")))

    def x(t):
        return 530 if n == 1 else 108 + (t - 1) * 844 / (n - 1)

    for p, (label, start, keys) in enumerate(panels if n else ()):
        top = 135 + 235 * p
        svg.append(f'<text x="38" y="{top-20}" font-size="17">{label}</text>')
        hi = max(max(r[start:start + len(keys)]) for r in rows) or 1
        for i in range(5):
            y = top + i * 37
            svg.append(f'<path d="M108 {y}h844" stroke="#d8e2e7"/>')
            svg.append(f'<text x="98" y="{y+5}" text-anchor="end">{hi*(4-i)/4:.4g}</text>')
        for tick in sorted({1 + round((n - 1) * i / 4) for i in range(5)}):
            svg.append(f'<text x="{x(tick):.1f}" y="{top+170}" text-anchor="middle">{tick}</text>')
        for j, key in enumerate(keys):
            color, left = colors[j], 532 + 144 * j
            # 商品和借贷可能全程重合，窄虚线保留底下的实线。
            style = f'stroke="{color}" stroke-width="{3 if j == 0 else 2}"'
            if j == 1:
                style += ' stroke-dasharray="6 4"'
            svg.append(f'<path d="M{left} {top-25}h26" {style}/>')
            svg.append(f'<text x="{left+31}" y="{top-20}">{key}</text>')
            points = " ".join(f"{x(r[0]):.2f},{top+148*(1-r[start+j]/hi):.2f}" for r in rows)
            if n == 1:
                cx, cy = points.split(",")
                svg.append(f'<circle cx="{cx}" cy="{cy}" r="{7-j*2}" fill="{color}"/>')
            else:
                svg.append(f'<polyline points="{points}" {style} fill="none"/>')
    return "\n".join(svg + ["</svg>", ""])


def summarize(directory: Path, *, progress=False):
    """以监护记录为准。只有正常退出才使用被测端给出的停止原因。"""
    def metadata(name):
        try:
            data = json.loads((directory / name).read_bytes())
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}

    start, watch, end = (metadata(f"{key}.json") for key in ("start", "watch", "end"))
    result, bins = accumulate(directory, progress)
    ready, stage, fingerprint, pid = {}, None, None, start.get("pid")
    try:
        for item in records(directory / "stages.jsonl"):
            stage = item.get("stage")
            pid = item.get("pid") or pid
            fingerprint = item.get("fingerprint") or fingerprint
            if stage == "ready":
                ready = item
    except (FileNotFoundError, ValueError) as exc:
        result["stage_error"] = str(exc)
    if progress and not watch:
        try:
            stage = (directory / "phase.txt").read_bytes().strip(b" \0\r\n").decode("ascii") or stage
        except (OSError, UnicodeError):
            pass
    reason = watch.get("reason")
    if reason == "exited":
        reason = end.get("reason") or "missing_end_record"
    elif not reason:
        reason = "running" if progress and not end else "missing_watch_record"
    result.update({key: start.get(key) for key in ("runtime", "smoke", "N", "H", "F", "seed", "target_ticks",
                                                   "start_utc", "total_physical_bytes")})
    result.update({key: watch.get(key) for key in ("stop_utc", "exit_code", "trigger_available_bytes",
                                                   "shortfall_gb", "max_sample_gap_ns", "peak_error",
                                                   "peak_job_bytes")})
    result.update(pid=pid, reason=reason, stage=watch.get("stage", stage), wall_ns=watch.get("elapsed_ns"),
                  error=watch.get("error") or end.get("error"),
                  verified=watch.get("reason") == "exited" and watch.get("exit_code") == 0
                  and end.get("verified") is True and end.get("last_tick") == result["last_timed_tick"],
                  fingerprint=fingerprint, initial_private_bytes=ready.get("private_bytes"))
    if start.get("runtime") == "esey":
        session = metadata("ready.json")
        if session.get("pid") == pid:
            result["startup_ns"] = session.get("startup_ns")
    for key in MEMORY:
        name = ("min_" if key == "available_bytes" else "peak_") + key
        select = min if key == "available_bytes" else max
        observed = [watch.get(name), ready.get(key), result["tick_extremes"].get(key)]
        result[name] = select((v for v in observed if v is not None), default=None)
    if not progress:
        (directory / "summary.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (directory / "curves.svg").write_text(curves(result, bins), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--progress", action="store_true")
    args = parser.parse_args()
    if not args.directory.is_dir():
        parser.error("请指定已有的单场目录")
    data = summarize(args.directory, progress=args.progress)
    print(json.dumps(data, ensure_ascii=False, indent=2))
