"""同一份初态和稀疏名册。策略运行期间不再访问可变的 Loader 声明。"""
from collections import ChainMap, defaultdict
from copy import copy
from fractions import Fraction
import json
from pathlib import Path

from driver.snapshot_reader import configuration
from ese.loader.roster import Roster
from ese.units import Units


class ProductNames:
    """读取流水只需商品名称和 ID。长期保留结果不应延长初始世界的寿命。"""
    def __init__(self, by_name):
        self._ids = {name: ids for (kind, name), ids in by_name.items() if kind == "good"}

    def __call__(self, key):
        if type(key) is int:
            if not 0 <= key < 2**32:
                raise ValueError(f"good ID 越界 {key}")
            return key
        matches = self._ids.get(key, ()) if isinstance(key, str) else ()
        if len(matches) != 1:
            raise ValueError(f"无法唯一解析 good {key!r}")
        return matches[0]


class Names:
    def __init__(self, roster, labels, *, initial=None, definition=None):
        self.roster = roster
        self.labels = {int(e): tuple(tags) for e, tags in labels.items()}
        self.initial = initial
        self.start_tick = 1
        self.definition = definition
        self.precision = initial.parameters[0] if initial is not None else definition["precision"]
        self.rate_precision = initial.parameters[1] if initial is not None else definition["rate_precision"]
        self.edits = {}
        self.count = initial.n_entities if initial is not None else len(definition["entity_kinds"])
        self.by_name = defaultdict(list)
        for kind, number, name in roster.rows():
            self.by_name[kind, name].append(number)
        self.goods = ProductNames(self.by_name)
        self.units = (Units.from_world(initial) if initial is not None else
                      Units(definition["precision"], definition["rate_precision"]))

    def for_run(self):
        live = copy(self)
        live.edits = {}
        live.labels = ChainMap({}, self.labels)
        return live

    def refresh(self, definition, changes):
        """只同步策略中需由名册补足的字段。精度变化会重新解释登记工资。"""
        if ("precision", None) in changes:
            self.precision, self.rate_precision = definition["precision"], definition["rate_precision"]
            self.units = Units(self.precision, self.rate_precision)
            changes.add(("enterprises", None))
        for table, entity in changes:
            if table == "precision":
                continue
            rows = definition[table]
            if table == "labels" and entity is None:
                self.labels = {int(i): tuple(tags) for i, tags in rows.items()}
                continue
            for key in rows if entity is None else (entity,):
                if table == "labels":
                    self.labels[int(key)] = tuple(rows.get(key, ()))
                elif table == "households":
                    self.edits["population", int(key)] = rows[key][0]
                else:
                    self.edits["wage", int(key)] = rows[key][1]

    @classmethod
    def from_snapshot(cls, path, roster):
        document = json.loads(Path(path).read_bytes())
        if not isinstance(document, dict):
            raise ValueError("运行档必须是世界或轮前存档")
        state = document.get("state") if "control_tick" in document else document
        try:
            definition = state["business"]["definition"]
            # 只向公开配置校验器交付所需字段，避免再次序列化账本和排程。
            labels, mode = configuration(json.dumps({
                "version": state["version"], "mode": state["mode"],
                "business": {"definition": {"labels": definition["labels"]}},
            }))
        except (TypeError, KeyError) as error:
            raise ValueError("运行档缺少版本、mode 或世界定义") from error
        if not isinstance(roster, Roster):
            roster = Roster.load(roster)
        names = cls(roster, labels, definition=definition)
        names.start_tick = state.get("tick")
        return names, mode

    def __call__(self, kind, key):
        if kind == "good":
            return self.goods(key)
        if kind in ("population", "wage") and (kind, key) in self.edits:
            return self.edits[kind, key]
        if kind == "entity_labels":
            return self.labels.get(key, ())
        if kind == "members":
            tag = self("label", key)
            return tuple(sorted(e for e, tags in self.labels.items() if tag in tags))
        if kind == "entity_kind":
            value = (self.initial.kind(key) if self.initial is not None
                     else self.definition["entity_kinds"][key])
            return value.lower()
        if kind == "population":
            if self.initial is not None:
                return self.initial.household(key)[0]
            return self.definition["households"][str(key)][0]
        if kind == "wage":
            if self.initial is not None:
                return self.units.world(self.initial).wage(key)
            return Fraction(self.definition["enterprises"][str(key)][1],
                            10 ** self.definition["precision"])
        if kind.endswith("_name"):
            return self.roster.name(kind[:-5], key)
        if kind == "label":
            kind = "entity_label"
        if type(key) is int:
            if not 0 <= key < 2**32 or (kind == "entity" and not 0 < key < self.count):
                raise ValueError(f"{kind} ID 越界 {key}")
            return key
        matches = self.by_name.get((kind, key), ()) if isinstance(key, str) else ()
        if len(matches) != 1:
            raise ValueError(f"无法唯一解析 {kind} {key!r}")
        return self(kind, matches[0])
