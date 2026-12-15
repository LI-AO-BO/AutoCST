"""Read iterative warnings separately from the final single-excitation CST FD equation solve."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re


@dataclass(frozen=True)
class IterationWarning:
    iteration: int
    residual: float


@dataclass(frozen=True)
class IterationReport:
    warnings: tuple[IterationWarning, ...]
    accuracy: float | None
    iterations: int | None
    limit: float
    postprocessed: bool
    complete_record: bool
    error_marker: bool
    native_success: bool | None

    @property
    def meets_limit(self) -> bool | None:
        if self.accuracy is None:
            return None
        return self.accuracy <= self.limit

    @property
    def checked(self) -> bool:
        """Only native completion and the equation residual, never field or energy validation."""
        return (self.native_success is True and self.complete_record and
                not self.error_marker and self.meets_limit is True)


def _residual(token: str) -> float:
    if not re.fullmatch(r"[+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?", token):
        raise ValueError("Invalid residual")
    x = float(token)
    if not math.isfinite(x) or (x == 0 and re.search("[1-9]", token.lower().split("e")[0])):
        raise ValueError("Residual outside floating-point range")
    return x


def iteration_warnings(text: str) -> tuple[IterationWarning, ...]:
    """Completed warnings from a single English message stream, including a partial live file.

    Re-read the full snapshot. Do not concatenate output.txt, message history
    and Model.log, which may contain the same event. A torn last line is ignored.
    """
    if not isinstance(text, str):
        raise TypeError("Expected log text")
    pattern = (r"Detected possible stagnation of the iterative solver[ \t]*"
               r"\((\S+)[ \t]+after[ \t]+(\d+)[ \t]+iterations?\.?\)")
    return tuple(IterationWarning(int(i), _residual(x)) for x, i in re.findall(pattern, text))


def inspect_iterations(text: str, *, limit: float, native_success: bool | None = None) -> IterationReport:
    """Check one English CST 2025 FD Model.log for one frequency and a single port excitation.

    Pass the actual bound native solver return separately. Missing completion
    or a partial log cannot pass. Reject repeated summary records rather than
    silently using the last. The caller verifies the input, mesh, result tree,
    excitation and original log identity; the parser makes no control decisions.
    """
    if type(limit) not in (int, float) or not 0 < limit < math.inf:
        raise ValueError("Expected a positive finite residual limit")
    if native_success is not None and type(native_success) is not bool:
        raise ValueError("Expected a Boolean native result or None")
    warnings = iteration_warnings(text)
    records = {}
    order = []
    error = False
    misplaced = False
    warnings_seen = 0
    for line in text.splitlines():
        part = re.sub(r"^\s*\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\s+", "", line).strip()
        if re.search(r"\*{3}\s*(?:fatal )?error\s*\*{3}|\b(?:aborted|calculation failed)\b", part, re.I):
            error = True
        if "Detected possible stagnation of the iterative solver" in part:
            warnings_seen += 1
            if "calculation" not in records or "Accuracy" in records:
                misplaced = True
        if "end" in records and part and part.strip("-"):
            misplaced = True
        key, _, value = part.partition(":")
        key, value = key.strip(), value.strip()
        if re.match(r"^Calculation \d+ of \d+\b", part):
            freq = re.fullmatch(r"Calculation 1 of 1\s*\(Frequency:\s*(\S+)\s+[kMGT]?Hz\)", part)
            if not freq or _residual(freq[1]) <= 0:
                raise ValueError("Expected one single-frequency calculation")
            key, value = "calculation", part
        elif part == "Postprocessing finished.":
            key, value = "end", part
        elif key not in ("Stimulation port", "Accuracy", "Iterations", "Total Solver Time"):
            continue
        if key in records:
            raise ValueError(f"Ambiguous repeated FD log entry: {key}")
        records[key] = value
        order.append(key)
    accuracy = _residual(records["Accuracy"]) if "Accuracy" in records else None
    count = records.get("Iterations")
    if count is not None and not re.fullmatch(r"\d+", count):
        raise ValueError("Invalid iteration count")
    iterations = int(count) if count is not None else None
    expected = ["calculation", "Stimulation port", "Accuracy", "Iterations", "Total Solver Time", "end"]
    timeline = [w.iteration for w in warnings]
    complete = (order == expected and all(records.values()) and not misplaced and
                warnings_seen == len(timeline) and iterations is not None and iterations > 0 and
                re.fullmatch(r"\d+(?:\.\d+)?\s*s(?:\s+.*)?", records["Total Solver Time"]) is not None and
                timeline == sorted(timeline) and all(0 < t <= iterations for t in timeline))
    return IterationReport(warnings, accuracy, iterations, float(limit), "end" in records,
                           complete, error, native_success)
