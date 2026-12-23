import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from glsim.state import TxStatus


ROUTE = "EW:2,EW+SC:1,SC:1"


def sample():
    dates = json.loads(Path(__file__).with_name("dates.json").read_bytes())
    return {name: {"division": name, "events": [{"date": d} for d in days]}
            for name, days in dates.items()}


def reply(data, status=200):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    return {"ok": {"response": {"status": status, "headers": {}, "body": body}}}


def capture(chain):
    chain.respond = lambda *_: reply(sample())
    return chain.call("capture", "2026")


def plan(chain, key, a="2026-12-30", b="2027-01-05", route=ROUTE):
    return json.loads(chain.call("plan", key, a, b, route))


def test_calendar_consensus_and_boundary(chain):
    def handle(req, i):
        assert req["url"] == "https://www.gov.uk/bank-holidays.json"
        events = sample()
        if i % 2:
            events["scotland"]["events"].reverse()
        events["scotland"]["events"][0]["title"] = str(i)
        return reply(events)

    chain.respond = handle
    result = chain.vote("2026")
    assert result.status == TxStatus.FINALIZED and result.votes == ["agree"] * 5
    key = result.result
    assert key == chain.call("latest_calendar", "2026")
    assert key == hashlib.sha256(chain.call("get_calendar", key).encode()).hexdigest()
    case = plan(chain, key)
    assert case["status"] == "MISSED" and case["release_margin_days"] == -1
    assert case["last_release"] == "2026-12-29" and case["finish"] == "2027-01-06"
    assert case["early"]["holiday_blocks"] == [
        ["2027-01-01", 2, ["EW", "SC"]], ["2027-01-04", 2, ["SC"]]]
    assert case["early"]["weekend_days"] == 2
    assert plan(chain, key, "2026-12-29")["status"] == "ON_TIME"
    assert plan(chain, key, route="EW:2,EW:1,SC:1")["finish"] == "2027-01-05"
    assert len(chain.calls) == 6
    assert capture(chain) == key


def test_change_rejected_or_versioned(chain):
    old = capture(chain)
    before = chain.call("get_calendar", old)
    revised = sample()
    revised["scotland"]["events"].append({"date": "2027-01-05"})
    chain.respond = lambda *_: reply(revised)
    new = chain.call("capture", "2026")
    assert new != old and chain.call("get_calendar", old) == before
    assert plan(chain, new)["finish"] == "2027-01-07"
    chain.calls.clear()
    chain.respond = lambda _, i: reply(sample() if i == 1 else revised)
    result = chain.vote("2026")
    assert result.status == TxStatus.UNDETERMINED and result.votes == ["disagree"] * 5
    assert chain.read_restored("latest_calendar", "2026") == new


def test_forward_and_backward_against_independent_enumeration(chain):
    key = capture(chain)
    holidays = sample()
    sc = {e["date"] for e in holidays["scotland"]["events"]}
    ni = {e["date"] for e in holidays["northern-ireland"]["events"]}
    for start in [date(2026, 3, 13), date(2026, 7, 9), date(2026, 11, 27), date(2026, 12, 21)]:
        days = [start + timedelta(days=i) for i in range(18)]
        first = [d for d in days if d.weekday() < 5 and str(d) not in ni]
        joint = [d for d in first if str(d) not in sc]
        for deadline in days[1:]:
            options = [(x, y) for x in first for y in joint if x < y <= deadline]
            report = plan(chain, key, str(start), str(deadline), "NI:1,SC+NI:1")
            assert (report["status"] == "ON_TIME") == bool(options)
            if options:
                assert report["finish"] == str(min(y for _, y in options))
                assert report["last_release"] == str(max(x for x, _ in options))
    assert len(chain.calls) == 1


def test_limits_and_edges(chain):
    k = capture(chain)
    assert plan(chain, "missing")["status"] == "UNKNOWN_CALENDAR"
    assert plan(chain, k, "2026-01-01", "2026-01-01", "NI:1")["late"]["status"] == "OUT_OF_COVERAGE"
    edge = plan(chain, k, "2027-12-31", "2027-12-31", "EW:2")
    assert edge["status"] == "MISSED" and "finish" not in edge
    assert plan(chain, k, "2026-01-02", "2026-01-02", "EW:1")["status"] == "ON_TIME"
    assert plan(chain, k, "2026-01-02", "2026-01-02", "SC:1")["status"] == "MISSED"
    assert plan(chain, k, "2025-12-31")["status"] == "OUT_OF_COVERAGE"
    assert plan(chain, k, "2026-02-29")["status"] == "INVALID_INPUT"
    assert plan(chain, k, "2027-05-01")["status"] == "INVALID_INPUT"
    assert plan(chain, k, "2026-01-01", "2027-01-05", ",".join(["EW+NI+SC:20"] * 8))["status"] == "ON_TIME"


@pytest.mark.parametrize("bad", ["", "EW:0", "EW:21", "EW:01", "EW+EW:1", "UK:2",
                                 "EW:-1", "SC:1,", "SC:3:2", ",".join(["NI:1"] * 9)])
def test_bad_routes(chain, bad):
    assert plan(chain, capture(chain), route=bad)["status"] == "INVALID_INPUT"


@pytest.mark.parametrize("year", ["1999", "2099", "26", "2026 ", "2026/2027"])
def test_year_before_http(chain, year):
    with pytest.raises(Exception, match="first year"):
        chain.call("capture", year)
    assert not chain.calls


@pytest.mark.parametrize("fault", ["missing", "truncated", "duplicate", "wrong", "bad_date",
                                   "http", "duplicate_key", "oversize", "corrupt", "missing_dec"])
def test_failed_feed(chain, fault):
    data = sample()
    sc = data["scotland"]
    if fault == "missing":
        del data["northern-ireland"]
    if fault == "truncated":
        sc["events"] = sc["events"][:10]
    if fault == "duplicate":
        sc["events"].append(sc["events"][0])
    if fault == "wrong":
        sc["division"] = "england-and-wales"
    if fault == "bad_date":
        sc["events"].append({"date": "2026-04-31"})
    if fault == "missing_dec":
        sc["events"] = [e for e in sc["events"] if not e["date"].startswith("2026-12")]
    if fault == "duplicate_key":
        data = b'{"z":1,"z":2,' + json.dumps(data).encode()[1:]
    if fault == "oversize":
        data = b" " * 262145
    if fault == "corrupt":
        data = b"\xff"
    chain.respond = lambda *_: reply(data, 503 if fault == "http" else 200)
    with pytest.raises(Exception, match="Could not verify"):
        chain.call("capture", "2026")
    assert not chain.call("latest_calendar", "2026")
