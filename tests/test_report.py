"""Tests for the reports."""

import json

import pytest

from leakmeter.measure import Result, Trial
from leakmeter.report import Request, as_json, failure_as_json, text

REQUEST = Request("login.c", 20)
PROVEN = Result(3, 3, 3, 1.0, exact=True, same_output=True)


def rows(report: str) -> dict[str, str]:
    """Return the table at the start of a text report."""
    lines = report.partition("\n\n")[0].split("\n")
    return {line[:23].strip(): line[23:] for line in lines}


def test_proven() -> None:
    """A proven result has one number and no range."""
    assert rows(text(REQUEST, 1, PROVEN)) == {
        "Leak": "1.58 bits per call (3 outcomes), proven",
        "Harness": "login.c",
        "Attacker inputs tried": "1, set in the harness",
        "Attacker sees": "1 byte",
        "Loop bound": "20, proven to be enough",
        "Checked by running": "no. Add --allow-run to let leakmeter compile and run this code",
    }


def test_estimated() -> None:
    """An estimate always shows its range and confidence."""
    result = Result(10496, 5832, 18892, 0.99, exact=False, same_output=True)
    shown = rows(text(REQUEST, 16, result))
    assert shown["Leak"] == "about 13.36 bits per call (10496 outcomes), estimated"
    assert shown["Range"] == (
        "12.51 to 14.21 bits (5832 outcomes to 18892 outcomes), 99% confidence"
    )
    assert shown["Attacker sees"] == "16 bytes"


def test_same_output_not_proven() -> None:
    """If something else may cause the outcomes, the number is only an upper limit."""
    result = Result(4, 1, 4, 1.0, exact=True, same_output=False)
    report = text(REQUEST, 1, result)
    assert rows(report)["Leak"] == "up to 2.00 bits per call (4 outcomes), estimated"
    assert rows(report)["Range"] == "0.00 to 2.00 bits (1 outcome to 4 outcomes)"
    assert "depends only on the secret ran out of time" in report
    assert (
        "depends only on the secret ran out of time"
        in json.loads(as_json(REQUEST, result))["notes"][0]
    )


@pytest.mark.parametrize(
    ("outcomes", "leak"),
    [
        (1, "0.00 bits per call (1 outcome), proven"),
        (2**50, "50.00 bits per call (about 2^50.00 outcomes), proven"),
        (2**8192, "8192.00 bits per call (about 2^8192.00 outcomes), proven"),
    ],
)
def test_small_and_large_counts(outcomes: int, leak: str) -> None:
    """No leak, and more outcomes than anyone wants to read."""
    result = Result(outcomes, outcomes, outcomes, 1.0, exact=True, same_output=True)
    assert rows(text(REQUEST, 1, result))["Leak"] == leak
    assert json.loads(as_json(REQUEST, result))["outcomes"] == outcomes


@pytest.mark.parametrize(
    ("trial", "shown", "ran", "reason"),
    [
        (
            Trial(512, 3),
            "yes, 512 secrets gave 3 outcomes",
            {"secrets": 512, "outcomes": 3},
            None,
        ),
        (Trial(skipped="it took longer than 9 s"), "no, it took longer than 9 s", None, "it took"),
    ],
)
def test_trial(trial: Trial, shown: str, ran: object, reason: str | None) -> None:
    """The report says whether the real code ran, and why not."""
    result = Result(3, 3, 3, 1.0, exact=True, same_output=True, trial=trial)
    assert rows(text(REQUEST, 1, result))["Checked by running"] == shown
    report = json.loads(as_json(REQUEST, result))
    assert report["checked_by_running"] == ran
    assert (report["not_run_because"] or "").startswith(reason or "")


def test_macros_are_shown() -> None:
    """Macros can change the function, so they are part of the report."""
    request = Request("login.c", 20, ("GENERIC_ERROR", "GUESS=7"))
    assert rows(text(request, 1, PROVEN))["Macros"] == "GENERIC_ERROR, GUESS=7"
    assert json.loads(as_json(request, PROVEN))["defines"] == ["GENERIC_ERROR", "GUESS=7"]


def test_every_report_states_the_assumptions() -> None:
    """Text and JSON both name the attacker input, the loop bound and repeated calls."""
    shown = text(REQUEST, 1, PROVEN)
    report = json.loads(as_json(REQUEST, PROVEN))
    for note in report["notes"]:
        assert f"- {note}" in shown
    notes = " ".join(report["notes"])
    assert "A different input could leak more" in notes
    assert "Repeated calls can leak more" in notes
    assert "Real time, cache and power are not measured" in notes
    assert report["attacker_inputs"] == 1
    assert report["loop_bound"] == 20


@pytest.mark.parametrize(("refused", "label"), [(True, "refused"), (False, None)])
def test_failure_has_the_same_keys_and_no_number(*, refused: bool, label: str | None) -> None:
    """A program can read every report the same way."""
    report = json.loads(failure_as_json(REQUEST, "why", refused=refused))
    assert list(report) == list(json.loads(as_json(REQUEST, PROVEN)))
    assert (report["label"], report["reason"]) == (label, "why")
    assert report["bits"] is report["outcomes"] is report["range"] is None
