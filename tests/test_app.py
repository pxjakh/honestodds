import json
import math

import pytest
from fastapi.testclient import TestClient

from honestodds.api import app
from honestodds.config import ROOT
from honestodds.service import SCENARIOS

client = TestClient(app)
ASK = {"as_of": "1999-12", "years": 3, "pot": 24000, "goal": 22000, "mix": 0.6, "limit": 0.1, "scenario": "none"}


def ask(**k):
    return client.post("/api/odds", json={**ASK, **k})


def numbers(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from numbers(v)
    elif isinstance(x, list):
        for v in x:
            yield from numbers(v)
    elif isinstance(x, float):
        yield x


@pytest.mark.parametrize("scenario", list(SCENARIOS))
@pytest.mark.parametrize("years", [1, 3, 5])
def test_every_scenario_is_finite_and_consistent(scenario, years):
    r = ask(scenario=scenario, years=years)
    assert r.status_code == 200
    d = r.json()
    assert all(math.isfinite(v) for v in numbers(d))
    a = d["after"]
    if a["odds"] is not None:
        assert 0 <= a["low"] <= a["high"] <= 1
        assert a["ending"]["p10"] <= a["ending"]["p50"] <= a["ending"]["p90"]


def test_missing_input_gives_no_number():
    a = ask(scenario="corrupt").json()["after"]
    assert a["status"] == "no_number" and a["odds"] is None
    assert a["flags"][0]["code"] == "MISSING"


def test_stale_input_holds_back():
    a = ask(scenario="stale").json()["after"]
    assert a["status"] == "held_back"
    assert "STALE" in [f["code"] for f in a["flags"]]


def test_volatility_shock_triggers_regime_flag_and_withholds_a_share():
    a = ask(scenario="volatility").json()["after"]
    assert "REGIME" in [f["code"] for f in a["flags"]]
    assert a["inside_limit"]["exists"] is False


def test_bigger_goal_is_never_safer():
    odds = [ask(goal=g).json()["after"]["odds"] for g in (15000, 20000, 25000, 30000)]
    assert odds == sorted(odds)


@pytest.mark.parametrize("bad", [
    {"as_of": "2031-01"}, {"as_of": "1950-01"}, {"as_of": "banana"}, {"as_of": "1999-13"}, {"years": 7}, {"pot": 0},
    {"pot": -5}, {"goal": 1e12}, {"goal": 1}, {"mix": 1.5}, {"mix": None}, {"limit": 0}, {"scenario": "aliens"},
])
def test_bad_requests_are_refused(bad):
    assert ask(**bad).status_code == 422


@pytest.mark.parametrize("bad", ["NaN", "Infinity"])
def test_non_finite_numbers_are_refused(bad):
    body = json.dumps(ASK).replace("24000", bad)
    r = client.post("/api/odds", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_every_answer_carries_the_notice():
    assert "not advice" in ask().json()["notice"]
    page = client.get("/").text
    assert "Not investment advice" in page


def test_no_promises_in_the_interface():
    text = " ".join((ROOT / "web" / f).read_text().lower() for f in ("index.html", "app.js"))
    for phrase in ("guaranteed", "risk-free return", "you should buy", "you should invest", "we recommend", "beat the market"):
        assert phrase not in text


def test_page_loads_nothing_from_the_network():
    text = "".join((ROOT / "web" / f).read_text() for f in ("index.html", "style.css", "app.js"))
    outside = text.replace("http://www.w3.org/2000/svg", "")
    assert "http://" not in outside and "https://" not in outside
