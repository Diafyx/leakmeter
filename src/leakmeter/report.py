"""Show the result of a measurement as text for people, or as JSON for programs."""

import json
import math
from dataclasses import dataclass

from leakmeter import __version__
from leakmeter.measure import NOT_ALLOWED, Result, Trial

# A count with more digits than this is shown as a power of 2.
_MOST_DIGITS = 15

_NOTES = (
    "The attacker input is fixed in the harness. A different input could leak more.",
    "This is for one call, the first after the program starts. Repeated calls can leak more.",
    "The secrets are the values that lm_valid accepts.",
    "The attacker sees only what lm_observe writes. Real time, cache and power are not measured.",
)
_NOT_PROVEN_SAME = (
    "The proof that the output depends only on the secret ran out of time. "
    "Something else may cause some of the outcomes, so the secret alone may leak less."
)


@dataclass(frozen=True)
class Request:
    """What the user asked to measure."""

    harness: str
    loop_bound: int
    defines: tuple[str, ...] = ()


def text(request: Request, obs_bytes: int, result: Result) -> str:
    """Return a report for people."""
    about = "" if result.exact else "about "
    if result.exact and not result.same_output:
        about = "up to "
    leak = f"{about}{result.bits:.2f} bits per call ({_outcomes(result.outcomes)})"
    rows = [("Leak", f"{leak}, {result.label}")]
    if result.low != result.high:
        rows.append(("Range", _range(result)))
    rows.append(("Harness", request.harness))
    if request.defines:
        rows.append(("Macros", ", ".join(request.defines)))
    rows += [
        ("Attacker inputs tried", "1, set in the harness"),
        ("Attacker sees", "1 byte" if obs_bytes == 1 else f"{obs_bytes} bytes"),
        ("Loop bound", f"{request.loop_bound}, proven to be enough"),
        ("Checked by running", _trial(result.trial)),
    ]
    lines = [f"{name:<23}{value}" for name, value in rows]
    return "\n".join([*lines, "", *(f"- {note}" for note in _notes(result))])


def as_json(request: Request, result: Result) -> str:
    """Return a report for programs."""
    trial = result.trial
    return _json(
        request,
        label=result.label,
        bits=result.bits,
        outcomes=result.outcomes,
        range={"low": result.low, "high": result.high, "confidence": result.confidence},
        same_output_proven=result.same_output,
        checked_by_running=None
        if trial.skipped
        else {"secrets": trial.secrets, "outcomes": trial.outcomes},
        not_run_because=trial.skipped or None,
        notes=_notes(result),
    )


def failure_as_json(request: Request, reason: str, *, refused: bool) -> str:
    """Return a report for programs when there is no number."""
    return _json(request, label="refused" if refused else None, reason=reason)


def _json(request: Request, **values: object) -> str:
    """Return every key, so a program never has to guess which ones are there."""
    report: dict[str, object] = {
        "leakmeter": __version__,
        "harness": request.harness,
        "defines": request.defines,
        "attacker_inputs": 1,
        "loop_bound": request.loop_bound,
        "label": None,
        "reason": None,
        "bits": None,
        "outcomes": None,
        "range": None,
        "same_output_proven": None,
        "checked_by_running": None,
        "not_run_because": None,
        "notes": _NOTES,
    }
    return json.dumps(report | values, indent=2)


def _notes(result: Result) -> tuple[str, ...]:
    return _NOTES if result.same_output else (_NOT_PROVEN_SAME, *_NOTES)


def _outcomes(count: int) -> str:
    if count == 1:
        return "1 outcome"
    if count >= 10**_MOST_DIGITS:
        return f"about 2^{math.log2(count):.2f} outcomes"
    return f"{count} outcomes"


def _range(result: Result) -> str:
    certain = "" if result.confidence == 1 else f", {result.confidence:.0%} confidence"
    return (
        f"{math.log2(result.low):.2f} to {math.log2(result.high):.2f} bits "
        f"({_outcomes(result.low)} to {_outcomes(result.high)}){certain}"
    )


def _trial(trial: Trial) -> str:
    if trial == NOT_ALLOWED:
        return "no. Add --allow-run to let leakmeter compile and run this code"
    if trial.skipped:
        return f"no, {trial.skipped}"
    return f"yes, {trial.secrets} secrets gave {_outcomes(trial.outcomes)}"
