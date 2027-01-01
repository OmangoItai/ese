"""只保留本次输出的边界。单位换算交给 ESE 的按需视图。"""
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
from pathlib import Path
import re

from ese.readonly import readonly_attributes


def _report_fields(row):
    # ESE 的文件报告和原生结果还含 moves。只取同一组逐轮字段，
    # 成交等明细沿用原序列，资产流水由 Result.moves 按日志区间提供。
    return {k: row[k] for k in ("tick", "expired", "cleared_past", "skipped", "proposed",
                                "layoffs", "accepted", "cleared_now", "defaults")}


def size(path):
    return path.stat().st_size if path is not None and path.exists() else 0


def protect_loader_input(path):
    """World.load 不传递原件路径，按公开的文件头保护世界和名册及其别名。"""
    if not path.is_file():
        return
    with path.open("rb") as stream:
        header = stream.read(32)
    if header.startswith(b"ESEWRLD2"):
        raise ValueError("输出不能覆盖初始世界文件")
    first = header.removeprefix(b"\xef\xbb\xbf").partition(b"\n")[0].partition(b"\r")[0]
    if re.fullmatch(rb'(?:kind|"kind"),(?:id|"id"),(?:name|"name")', first):
        raise ValueError("输出不能覆盖名册文件")


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Segment:
    path: Path
    start: int
    end: int

    def __iter__(self):
        if self.start == self.end:
            return
        with self.path.open("rb") as stream:
            stream.seek(self.start)
            while stream.tell() < self.end:
                line = stream.readline(self.end - stream.tell())
                if not line.endswith(b"\n"):
                    raise EOFError(f"输出文件已被截断 {self.path}")
                yield json.loads(line)


@readonly_attributes
@dataclass(frozen=True, slots=True, eq=False)
class Row(Mapping):
    _fields: Mapping

    def __iter__(self):
        return iter(self._fields)

    def __len__(self):
        return len(self._fields)

    def __getitem__(self, key):
        return self._fields[key]

    def __getattr__(self, key):
        try:
            return self._fields["qty" if key == "quantity" else key]
        except KeyError:
            raise AttributeError(key) from None


@readonly_attributes
@dataclass(frozen=True, slots=True, eq=False)
class Rows(Sequence):
    _data: Sequence

    def __len__(self):
        return len(self._data)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return tuple(Row(row) for row in self._data[index])
        return Row(self._data[index])


class Report(Row):
    __slots__ = ()

    @property
    def accepted(self):
        return Rows(self._fields["accepted"])

    @property
    def defaults(self):
        return Rows(self._fields.get("defaults", ()))


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Reports:
    _scales: list
    _source: object
    _limit: int

    def _units(self, tick):
        if len(self._scales) == 1:
            return self._scales[0][1]
        at = bisect_right(self._scales, tick, key=lambda entry: entry[0]) - 1
        return self._scales[at][1]

    def __iter__(self):
        if isinstance(self._source, Segment):
            for row in self._source:
                yield Report(self._units(row["tick"]).report(_report_fields(row)))
        else:
            for index in range(self._limit):
                row = self._source[index]
                yield Report(self._units(row["tick"]).report(row))


@readonly_attributes(name="result")
@dataclass(frozen=True, slots=True)
class Result:
    status: str
    ticks: int
    tick: int
    mode: str
    reports: Reports
    _moves: Segment | None
    _goods: object
    build_seconds: float = 0.0

    def moves(self, *, good=None, tick=None, kind=None):
        return self._select(good, tick, kind, delivery=False)

    def deliveries(self, good, *, tick=None):
        return self._select(good, tick, "t3_settle", delivery=True)

    def _select(self, good, tick, kind, *, delivery):
        if self._moves is None:
            raise ValueError("请在 run() 中指定 log 路径")
        number = self._goods(good) if delivery or good is not None else None
        if delivery and number < 2:
            return iter(())
        return (self.reports._units(row["tick"]).move(row) for row in self._moves
                if (number is None or row["good_id"] == number)
                and (tick is None or row["tick"] == tick)
                and (kind is None or row["kind"] == kind))


class Output:
    def __init__(self, names, reports, log, inputs):
        self.names = names
        self.build_seconds = 0.0
        self.scales = [(0, names.units)]
        self.rows = []
        self._journal = None
        self._offset = 0
        self._paused = None
        self.file = None if type(reports) is bool else _path(reports)
        self.log = None if log is None else _path(log)
        self.inputs = inputs
        self.memory = reports is True
        self.check()
        self.starts = size(self.file), size(self.log)

    def check(self, save=None):
        paths = [*self.inputs]
        for path in (self.file, self.log, save):
            if path is None:
                continue
            if path.is_dir() or not path.parent.is_dir():
                raise ValueError(f"输出路径无效 {path}")
            protect_loader_input(path)
            if any(path.resolve() == other.resolve() or
                   (path.exists() and other.exists() and path.samefile(other))
                   for other in paths):
                raise ValueError("输入、报告、流水与另存须使用不同文件")
            paths.append(path)

    def options(self, *, native_directory=None):
        # 驻留程序的终态报告在暂停时不可见。内存模式在本场临时目录中传输，
        # 文件模式只向用户文件写一次。两种路径均关闭原生端的全程积累。
        if native_directory is not None and self.memory:
            self._journal = Path(native_directory) / "reports.jsonl"
        target = self.file or self._journal
        return dict(units="actual", hashes=False, reports=None if target else self.memory,
                    report_log=target, log=self.log)

    def append(self, row):
        # 收到即取逐轮字段，释放该轮嵌入的 moves，避免在停稳时先积攒整段流水。
        self.rows.append(_report_fields(row))

    def _receive(self, ticks):
        if self._journal is not None:
            end = size(self._journal)
            for row in Segment(self._journal, self._offset, end):
                self.append(row)
            self._offset = end
        if self.memory and len(self.rows) != ticks:
            raise ValueError(f"报告条数 {len(self.rows)} 与已完成轮数 {ticks} 不符")

    def set_units(self, tick, units):
        if self.scales[-1][0] == tick:
            self.scales.pop()
        if units is not self.scales[-1][1]:
            self.scales.append((tick, units))

    def check_resume(self):
        """恢复前只查两个文件的尾位置。不能把别场追加的行纳入本次结果。"""
        if self._paused is None:
            return
        _, report_end, move_end = self._paused
        for label, path, end in (("报告", self.file, report_end), ("流水", self.log, move_end)):
            if path is not None and size(path) != end:
                raise ValueError(f"暂停期间{label}文件长度已变化，无法继续运行 {path}")
        self.check()

    def result(self, status, ticks, tick, mode):
        self._receive(ticks)
        start, move_start = self.starts
        if status == "terminated" and self._paused is not None and self._paused[0] == ticks:
            # 从暂停直接结束时没有新增业务，沿用停稳时的边界。
            _, end, move_end = self._paused
        else:
            end, move_end = size(self.file), size(self.log)
        if status == "paused":
            self._paused = ticks, end, move_end
        rows = Segment(self.file, start, end) if self.file else self.rows
        moves = Segment(self.log, move_start, move_end) if self.log else None
        return Result(status, ticks, tick, "central" if mode == "allocate" else mode,
                      Reports(self.scales, rows, len(self.rows)), moves, self.names.goods,
                      self.build_seconds)


def _path(value):
    if not value:
        raise ValueError("输出路径不能为空")
    return Path(value).absolute()
