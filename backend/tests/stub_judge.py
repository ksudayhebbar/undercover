"""Stands in for Jev in the tests."""

from types import SimpleNamespace

from backend import judge


def answer(score=2.0, probabilities=None, grounds=0.9, section=0.2, cost=0.00003):
    """Return the judge's answer to its three questions."""
    chances = probabilities or {"0": 0.0, "1": 0.1, "2": 0.8, "3": 0.1}
    return SimpleNamespace(
        answers={
            "grade": SimpleNamespace(score=score, probabilities=chances),
            "same_grounds": SimpleNamespace(noul=grounds),
            "same_section": SimpleNamespace(noul=section),
        },
        usage=SimpleNamespace(cost=cost),
    )


def stub_judge(monkeypatch, ask=lambda _: answer()):
    """Have the judge answer with a function of the state it is given."""
    monkeypatch.setattr(judge, "ask", ask)
