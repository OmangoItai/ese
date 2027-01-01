"""Python 只读视图的属性诊断，拒绝写入时不求值属性本身。"""
from dataclasses import FrozenInstanceError


def readonly_attributes(cls=None, *, name=None):
    """用于已经冻结的记录，放在 @dataclass(frozen=True, slots=True) 之外。

    slots 会生成新类。部分 Python 版本生成的冻结方法仍对旧类调用 super，
    写属性、别名或动态字段时因而抛出无关的 TypeError。保留原有初始化、
    比较和序列化，只替换实例的赋值和删除入口。
    """
    if cls is None:
        return lambda record: readonly_attributes(record, name=name)

    def reject(self, field, *args):
        owner = name(self) if callable(name) else name or type(self).__name__.lstrip("_")
        raise FrozenInstanceError(f"{owner}.{field} 是只读属性")

    cls.__setattr__ = reject
    cls.__delattr__ = reject
    return cls


def readonly_property(getter):
    """同一对象还有可写属性时，只保护指定属性。"""
    def reject(self, *args):
        owner = type(self).__name__.lstrip("_")
        raise FrozenInstanceError(f"{owner}.{getter.__name__} 是只读属性")

    return property(getter, reject, reject)
