"""Machine-readable diagnostics shared by the planner and native loader."""
from dataclasses import KW_ONLY, dataclass
from typing import NoReturn

from ..readonly import readonly_attributes


@readonly_attributes
@dataclass(frozen=True, slots=True)
class SourceSpan:
    origin: str
    line: int
    column: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Diagnostic:
    severity: str
    code: str
    message: str
    _: KW_ONLY
    source: SourceSpan | None = None
    batch_key: str | None = None
    batch_index: int | None = None
    entity_id: int | None = None
    field_path: str | None = None
    actual: str | None = None
    expected: str | None = None
    count: int = 1


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Report:
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def warnings(self):
        return tuple(d for d in self.diagnostics if d.severity == "Warning")

    @property
    def errors(self):
        return tuple(d for d in self.diagnostics if d.severity == "Error")

    @property
    def ok(self):
        return not self.errors


class ValidationError(ValueError):
    def __init__(self, report: Report):
        self.report = report
        super().__init__("\n".join(
            f"{d.code} {d.field_path or ''} {d.message}" for d in report.errors
        ))


def fail(code: str, message: str, **details) -> NoReturn:
    raise ValidationError(Report((Diagnostic("Error", code, message, **details),)))
