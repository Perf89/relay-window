# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

"""Bidirectional UK handoff scheduling over an agreed two-year calendar."""

import hashlib
import json
import re
from datetime import date, timedelta

from genlayer import TreeMap, gl


SOURCE = "https://www.gov.uk/bank-holidays.json"
DIVISIONS = {"EW": "england-and-wales", "NI": "northern-ireland", "SC": "scotland"}


def pack(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def strict_object(items) -> dict:
    obj = {}
    for k, v in items:
        if k in obj:
            raise ValueError("Duplicate field")
        obj[k] = v
    return obj


def day(value: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)


def observe(year: int) -> str:
    response = gl.nondet.web.get(SOURCE)
    if response.status != 200 or not 1 <= len(response.body) <= 262144:
        raise ValueError("Feed unavailable")
    raw = json.loads(response.body.decode("utf-8"), object_pairs_hook=strict_object)
    holidays = {}
    for code, name in DIVISIONS.items():
        block = raw[name]
        events = block["events"]
        if block["division"] != name or not isinstance(events, list) or len(events) > 600:
            raise ValueError("Wrong calendar")
        days = set()
        for event in events:
            stamp = event["date"]
            d = day(stamp)
            if year <= d.year <= year + 1:
                if stamp in days:
                    raise ValueError("Duplicate holiday")
                days.add(stamp)
        # Detect absent or visibly truncated years. The publisher remains trusted
        # for the completeness of individual dates within these bounds.
        for y in (year, year + 1):
            dates = sorted(s for s in days if s.startswith(str(y) + "-"))
            if not 8 <= len(dates) <= 30 or dates[0][5:7] != "01" or dates[-1][5:7] != "12":
                raise ValueError("Missing calendar coverage")
        holidays[code] = sorted(days)
    return pack(holidays)


def parse(route: str) -> list:
    stages = []
    if len(route) > 120 or len(route.split(",")) > 8:
        raise ValueError("Route too large")
    for stage in route.split(","):
        codes, count = stage.strip().split(":")
        group = sorted(codes.split("+"))
        if (len(set(group)) != len(group) or not set(group).issubset(DIVISIONS)
                or not re.fullmatch(r"[1-9]|1[0-9]|20", count)):
            raise ValueError("Invalid stage")
        stages.append((group, int(count)))
    return stages


def walk(stages: list, start: date, step: int, closed: dict, bounds: tuple) -> dict:
    cursor = start
    trace = []
    skipped = 0
    impacts = []
    order = list(range(len(stages)))
    if step < 0:
        order.reverse()
    for i in order:
        regions, cost = stages[i]
        used = []
        while len(used) < cost:
            if not bounds[0] <= cursor <= bounds[1]:
                return {"status": "OUT_OF_COVERAGE", "stage": i + 1}
            stamp = cursor.isoformat()
            if cursor.weekday() >= 5:
                skipped += 1
            else:
                blockers = [code for code in regions if stamp in closed[code]]
                if blockers:
                    impacts.append([stamp, i + 1, blockers])
                else:
                    used.append(stamp)
            cursor += timedelta(days=step)
        trace.append({"stage": i + 1, "start": min(used), "end": max(used)})
    return {"status": "OK", "steps": sorted(trace, key=lambda row: row["stage"]),
            "holiday_blocks": sorted(impacts), "weekend_days": skipped}


def forecast(calendar: dict, release: str, deadline: str, route: str) -> dict:
    y = calendar["year"]
    bounds = (date(y, 1, 1), date(y + 1, 12, 31))
    try:
        a, b = day(release), day(deadline)
        stages = parse(route)
    except (ValueError, TypeError):
        return {"status": "INVALID_INPUT"}
    if a > b:
        return {"status": "INVALID_INPUT"}
    if a < bounds[0] or b > bounds[1]:
        return {"status": "OUT_OF_COVERAGE"}
    closed = {k: set(v) for k, v in calendar["holidays"].items()}
    early = walk(stages, a, 1, closed, bounds)
    late = walk(stages, b, -1, closed, bounds)
    # A feasible path between in-range endpoints always fits both walks.
    feasible = early["status"] == "OK" and early["steps"][-1]["end"] <= deadline
    answer = {"status": "ON_TIME" if feasible else "MISSED", "early": early, "late": late}
    if early["status"] == "OK":
        answer["finish"] = early["steps"][-1]["end"]
    if late["status"] == "OK":
        latest = late["steps"][0]["start"]
        answer["last_release"] = latest
        answer["release_margin_days"] = (day(latest) - a).days
    return answer


class RelayWindow(gl.Contract):
    calendars: TreeMap[str, str]
    latest: TreeMap[str, str]

    def __init__(self) -> None:
        self.calendars = TreeMap()
        self.latest = TreeMap()

    @gl.public.write
    def capture(self, first_year: str) -> str:
        if not re.fullmatch(r"20[0-9]{2}", first_year) or first_year == "2099":
            raise gl.vm.UserError("Expected a first year from 2000 to 2098")
        year = int(first_year)

        def leader() -> str:
            try:
                return observe(year)
            except Exception:
                return ""

        def validator(proposal) -> bool:
            return isinstance(proposal, gl.vm.Return) and proposal.calldata == leader()

        raw = gl.vm.run_nondet_unsafe(leader, validator)
        if not raw:
            raise gl.vm.UserError("Could not verify two calendar years for all divisions")
        record = pack({"source": SOURCE, "schema": 1, "year": year, "holidays": json.loads(raw)})
        key = hashlib.sha256(record.encode()).hexdigest()
        self.calendars[key] = record
        self.latest[first_year] = key
        return key

    @gl.public.view
    def latest_calendar(self, first_year: str) -> str:
        return self.latest.get(first_year, "")

    @gl.public.view
    def get_calendar(self, calendar_id: str) -> str:
        return self.calendars.get(calendar_id, "")

    @gl.public.view
    def plan(self, calendar_id: str, release: str, deadline: str, route: str) -> str:
        record = self.calendars.get(calendar_id, "")
        if not record:
            return pack({"status": "UNKNOWN_CALENDAR"})
        return pack(forecast(json.loads(record), release, deadline, route))
