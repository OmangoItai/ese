"""主体策略挂载。名册只在 Python 侧将主体标签文本解析成 ID。"""
import csv
from collections import defaultdict
from collections.abc import Mapping
from functools import wraps
from math import isfinite
from pathlib import Path


def decide(*, labels=(), mode="each", entity_id=None):
    """将装饰后的函数放入 strategies["decide"] 列表，不做全局注册。

    each 接收一个只读 self，once 接收 subjects[id]。第二个必填形参接收 plan，
    返回 (原 plan, next_tick)，间隔为正整数。单参数策略仍可返回 DecideDecl 或按主体 ID 组织的声明。
    """
    if not isinstance(labels, (list, tuple)) or bool(labels) == (entity_id is not None):
        raise ValueError("decide 须指定非空 labels 或一个 entity_id")
    if mode not in ("each", "once") or (entity_id is not None and mode != "each"):
        raise ValueError("decide 的 mode 须为 each 或 once，专属主体只能用 each")
    tags = tuple(labels)

    def decorate(fn):
        if not callable(fn):
            raise ValueError("decide 挂载项必须是可调用函数")

        @wraps(fn)
        def mounted(*args, **kwargs):
            return fn(*args, **kwargs)
        mounted.__ese_decide__ = (entity_id, tags, mode)
        return mounted
    return decorate


def _label_id(value):
    if type(value) is not int or not 0 <= value < 2**32:
        raise ValueError(f"主体标签 ID 无效 {value!r}")
    return value


def _roster(path):
    names = defaultdict(set)
    if path is None:
        return names
    try:
        stream = Path(path).open(encoding="utf-8-sig", newline="")
    except OSError as error:
        raise ValueError(f"无法读取主体标签名册 {path}") from error
    with stream:
        rows = csv.reader(stream)
        if next(rows, None) != ["kind", "id", "name"]:
            raise ValueError("名册列须为 kind,id,name")
        for kind, raw_id, name in rows:
            if kind == "entity_label" and name:
                names[name].add(_label_id(int(raw_id)))
    return names


def _items(mapping, name):
    if not isinstance(mapping, Mapping):
        raise ValueError(f"{name} 须为映射")
    return mapping.items()


def _entries(config):
    # 旧式函数、entities、labels、default 仍接收 DecisionCtx。
    if isinstance(config, Mapping):
        unknown = config.keys() - {"entities", "labels", "default"}
        if unknown:
            raise ValueError(f"未知 decide 配置 {unknown}")
        for entity, fn in _items(config.get("entities", {}), "decide.entities"):
            if entity is None:
                raise ValueError("专属 entity_id 无效")
            yield entity, (), "context", fn
        for tag, fn in _items(config.get("labels", {}), "decide.labels"):
            yield None, (tag,), "context", fn
        if config.get("default") is not None:
            yield None, (), "context", config["default"]
    elif config is not None:
        functions = config if isinstance(config, (list, tuple)) else (config,)
        for fn in functions:
            entity, tags, mode = getattr(fn, "__ese_decide__", (None, (), "context"))
            yield entity, tags, mode, fn


class DecisionTable:
    """挂载项按位置区分。选择时只考虑某一主体实际命中的标签。"""

    def __init__(self, config, priority, roster):
        names = None

        def resolve(tag):
            nonlocal names
            if not isinstance(tag, str):
                return _label_id(tag)
            if names is None:
                names = _roster(roster)
            ids = names.get(tag, ())
            if len(ids) != 1:
                raise ValueError(f"名册中无法唯一解析主体标签 {tag!r}")
            return next(iter(ids))

        self.priority = {}
        for tag, value in _items(priority, "priority"):
            label = resolve(tag)
            if type(value) is not int and not (type(value) is float and isfinite(value)):
                raise ValueError(f"priority[{tag!r}] 须为有限数值")
            if self.priority.setdefault(label, value) != value:
                raise ValueError(f"主体标签 {label} 的 priority 冲突")

        entries = []
        self.entities = {}
        self.by_label = defaultdict(list)
        self.default = None
        for slot, (entity, tags, mode, fn) in enumerate(_entries(config)):
            if not callable(fn):
                raise ValueError("decide 挂载项必须是可调用函数")
            entries.append((mode, fn))
            if entity is not None:
                if type(entity) is not int or entity <= 0 or entity in self.entities:
                    raise ValueError(f"专属 entity_id 无效或重复 {entity!r}")
                self.entities[entity] = slot
            elif tags:
                for label in set(map(resolve, tags)):
                    self.by_label[label].append(slot)
            elif self.default is None:
                self.default = slot
            else:
                raise ValueError("decide 默认函数重复")
        self.entries = tuple(entries)

    def _select(self, entity, tags):
        if entity in self.entities:
            return self.entities[entity]
        if not tags or not self.by_label:
            return self.default
        matches = {tag: self.by_label[tag] for tag in tags if tag in self.by_label}
        if not matches:
            return self.default
        candidates = {slot for slots in matches.values() for slot in slots}
        if len(candidates) == 1:
            return candidates.pop()
        missing = matches.keys() - self.priority.keys()
        if missing:
            raise ValueError(f"主体 {entity} 的竞争标签缺少 priority {sorted(missing)}")
        highest = max(self.priority[tag] for tag in matches)
        winners = {slot for tag, slots in matches.items() if self.priority[tag] == highest
                   for slot in slots}
        if len(winners) != 1:
            raise ValueError(f"主体 {entity} 的不同 decide 挂载项 priority 并列最高")
        return winners.pop()

    def scopes(self, count, labels):
        if any(e >= count for e in self.entities):
            raise ValueError("专属 entity_id 超出世界范围")
        scopes = []
        groups = {}
        if not self.entries:
            return scopes
        for entity in range(1, count):
            slot = self._select(entity, labels.get(entity, ()))
            if slot is None:
                continue
            mode, _ = self.entries[slot]
            if mode == "once":
                if slot not in groups:
                    groups[slot] = []
                    scopes.append((slot, groups[slot]))
                groups[slot].append(entity)
            else:
                scopes.append((slot, [entity]))
        return scopes
