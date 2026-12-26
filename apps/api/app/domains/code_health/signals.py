"""Versioned review priorities from code, history and test evidence."""

from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Rule = Literal[
    "syntax",
    "mutable_default",
    "silent_error",
    "blocking_sleep",
    "empty_catch",
    "large_function",
    "zero_division",
    "duplicate_key",
    "tuple_assert",
    "literal_identity",
    "literal_call",
    "index_out_of_range",
    "zero_slice_step",
    "unpack_mismatch",
    "invalid_raise",
]
ADVICE = {
    "syntax": "Fix the parser error first. Run the module's compile check and tests.",
    "mutable_default": "Use a None default and allocate a fresh collection in the function. Test two consecutive calls.",
    "silent_error": "Catch a specific exception. Test the failure path and record enough context to diagnose it.",
    "blocking_sleep": "Use await asyncio.sleep in async code. Check concurrent requests during the delay.",
    "empty_catch": "Handle the rejected operation or report a recoverable error. Test the rejected promise.",
    "large_function": "Extract independently testable branches after covering current behavior with tests.",
    "zero_division": "The divisor is zero. Check the intended value and test how zero inputs should be handled.",
    "duplicate_key": "This key overwrites an earlier entry in the same dictionary. Check which value should survive.",
    "tuple_assert": "A non-empty tuple is always truthy. Put the message after the condition, as in assert valid, 'Invalid input'.",
    "literal_identity": "Identity can depend on literal reuse. Use == or != to compare values.",
    "literal_call": "This literal cannot be called. Check for a missing comma or operator before the parentheses.",
    "index_out_of_range": "This index is outside the literal sequence. Check its length and remember that the first index is zero.",
    "zero_slice_step": "A slice step of zero raises ValueError. Choose a nonzero step or omit the step.",
    "unpack_mismatch": "The literal sequence and the unpacking target have different lengths. Check each assigned value.",
    "invalid_raise": "Raising this literal causes TypeError. Raise an exception such as ValueError with a useful message.",
}
WEIGHTS = {
    "syntax": 70,
    "mutable_default": 30,
    "silent_error": 16,
    "blocking_sleep": 30,
    "empty_catch": 16,
    "large_function": 6,
    "zero_division": 40,
    "duplicate_key": 25,
    "tuple_assert": 25,
    "literal_identity": 15,
    "literal_call": 40,
    "index_out_of_range": 40,
    "zero_slice_step": 40,
    "unpack_mismatch": 40,
    "invalid_raise": 40,
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finding(Input):
    rule: Rule
    line: int = Field(ge=1, le=1_000_000)


Count = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]
Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Prediction(Input):
    risk: int = Field(ge=0, le=100, strict=True)
    driver: Literal[
        "past changes", "past fixes", "recent changes", "recent fixes", "recency", "small changes"
    ]


class ModelReport(Input):
    status: Literal["insufficient", "active", "baseline"]
    target: Literal[
        "Confirmed fix in the next 5 commits", "Fix-related commit in the next 5 commits"
    ]
    training_rows: Count
    positives: Count
    validation_rows: Count
    validation_positives: Count
    precision_at_20: Fraction | None
    baseline_at_20: Fraction | None
    reviewed_at_20: Count | None = None
    reason: str = Field(max_length=180)

    @model_validator(mode="after")
    def check_evidence(self):
        if self.positives > self.training_rows or self.validation_positives > self.validation_rows:
            raise ValueError("Positive examples exceed file observations")
        if self.reviewed_at_20 is not None:
            if self.status == "insufficient" or not (
                (self.validation_rows + 4) // 5 <= self.reviewed_at_20 <= self.validation_rows
            ):
                raise ValueError("Invalid top-fifth review budget")
            for value in (self.precision_at_20, self.baseline_at_20):
                # Precision is rounded to six places by the scanner.
                if (
                    value is not None
                    and (value - 0.00000051) * self.reviewed_at_20 > self.validation_positives
                ):
                    raise ValueError("More hits than positive observations")
        if self.status == "insufficient":
            if self.precision_at_20 is not None or self.baseline_at_20 is not None:
                raise ValueError("Insufficient history cannot produce validation metrics")
        elif (
            self.positives < 15
            or self.training_rows - self.positives < 15
            or self.validation_positives < 3
            or self.precision_at_20 is None
            or self.baseline_at_20 is None
            or (self.status == "active") != (self.precision_at_20 > self.baseline_at_20)
        ):
            raise ValueError("Model evidence is inconsistent with its activation status")
        return self


class Module(Input):
    path: str = Field(min_length=1, max_length=320)
    changes: int = Field(ge=0, le=500)
    fix_commits: int = Field(ge=0, le=500)
    confirmed_defects: int = Field(ge=0, le=1_000_000)
    findings: list[Finding] = Field(max_length=8)
    prediction: Prediction | None = None
    covered_lines: Count | None = None
    executable_lines: Count | None = None
    failed_tests: Count | None = None
    tests: Count | None = None

    @model_validator(mode="after")
    def validate_signals(self):
        path = PurePosixPath(self.path)
        if (
            path.is_absolute()
            or ".." in path.parts
            or str(path) != self.path
            or ":" in self.path
            or "\\" in self.path
            or not self.path.isprintable()
            or path.suffix.lower() not in {".py", ".js", ".ts", ".tsx", ".jsx"}
        ):
            raise ValueError("Expected a relative source file path")
        if self.fix_commits > self.changes:
            raise ValueError("Fix count exceeds observed commits")
        for value, total in [
            (self.covered_lines, self.executable_lines),
            (self.failed_tests, self.tests),
        ]:
            if (value is None) != (total is None) or (value or 0) > (total or 0):
                raise ValueError("Invalid pair of measured counts")
        return self


class Snapshot(Input):
    revision: str = Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64}|uncommitted)$")
    dirty: bool
    commits: int = Field(ge=0, le=500)
    skipped: int = Field(ge=0)
    modules: list[Module] = Field(min_length=1, max_length=2000)
    model: ModelReport | None = None

    @model_validator(mode="after")
    def validate_snapshot(self):
        if len({m.path for m in self.modules}) != len(self.modules):
            raise ValueError("Duplicate path")
        if any(m.changes > self.commits for m in self.modules):
            raise ValueError("Change count exceeds the history window")
        active = self.model is not None and self.model.status == "active"
        if active and self.commits < 55:
            raise ValueError("Too few commits for a validated model")
        if not active and any(m.prediction is not None for m in self.modules):
            raise ValueError("Learned file scores require an active model")
        return self


def rank(snapshot: Snapshot) -> dict:
    rows = []
    for module in snapshot.modules:
        uncovered = (
            (1 - (module.covered_lines or 0) / module.executable_lines)
            if module.executable_lines
            else 0
        )
        signals = {
            "confirmed": min(45, module.confirmed_defects * 15),
            "fixes": min(24, module.fix_commits * 8),
            "changes": min(15, module.changes * 2),
            "code": min(70, sum(WEIGHTS[f.rule] for f in module.findings)),
            "quality": round(10 * uncovered) + min(20, 10 * (module.failed_tests or 0)),
            "forecast": round(module.prediction.risk / 5) if module.prediction else 0,
        }
        score = min(100, sum(signals.values()))
        row = module.model_dump()
        row["points"] = signals
        row["score"] = score
        for finding in row["findings"]:
            finding["advice"] = ADVICE[finding["rule"]]
        rows.append(row)
    rows.sort(key=lambda r: (-r["score"], -r["confirmed_defects"], r["path"]))
    return {
        **snapshot.model_dump(exclude={"modules"}),
        "method": "review-v2",
        "scanned": len(rows),
        "flagged": sum(bool(r["findings"]) for r in rows),
        "modules": rows[:100],
    }
