# Relay Window

A print shop in England needs two days to prepare a job. A Scottish partner must join the handoff for a day and then needs one more day to finish. Can the shop accept a December 30 release for delivery on January 5? **No.** The latest workable release is December 29. The calendar trace shows exactly which division delayed the work.

[Contract source](contracts/relay_window.py) · [Explorer](https://explorer-studio.genlayer.com/address/0x4eCDBfF1FdBB48d56236a9081DfbadbC9d8b8C34) · [Deploy receipt](https://explorer-studio.genlayer.com/tx/0x2eb105d1dd9e0bd9c175026af6ce6cd4faa5687a948ab4c9f832c7e923b3c452) · [Calendar capture](https://explorer-studio.genlayer.com/tx/0x7b9d579d6a6b2d90d8129099979bfce8138329a60cf1cb7c45978de8b22a52a4)

## Replay the finalized example

Both transactions finalized on Studionet (chain 61999) on 23 December 2026 using normal consensus. The [replay file](examples/studionet.json) contains the exact inputs and nine reads checked against finalized state. For JSON text returns, compare decoded values. The deployed source matches this file byte for byte.

| Field | Value |
| --- | --- |
| Contract | `0x4eCDBfF1FdBB48d56236a9081DfbadbC9d8b8C34` |
| calendar_id | `d47e626e85cf41bbcd9bd342374a3ad18a5bda9a1cb6de4ca624a9cb27ddaa06` |
| Source SHA-256 | `b501f1a25fc7d194bf2e3a14bf95b995ab251c7dfe5acfd4d714d2baaa6efc40` |

Open the deployed address in [Studio](https://studio.genlayer.com/). Call `get_calendar(calendar_id)` to inspect the dates. Call `plan(calendar_id, release, deadline, route)` with the same ID and any row below. A fresh write is unnecessary.

| Release | Deadline | Route | Finish | Outcome |
| --- | --- | --- | --- | --- |
| 2026-12-30 | 2027-01-05 | `EW:2,EW+SC:1,SC:1` | 2027-01-06 | MISSED |
| 2026-12-29 | 2027-01-05 | `EW:2,EW+SC:1,SC:1` | 2027-01-05 | ON_TIME |
| 2026-12-30 | 2027-01-05 | `EW:2,EW:1,SC:1` | 2027-01-05 | ON_TIME |

On the first route, December 30 and 31 are preparation days. January 1 is closed in both regions. January 2 and 3 are the weekend. Only Scotland blocks January 4. The joint step runs on January 5 and the final step on January 6. The last row is a different operating policy where the middle step only needs England and Wales.

## Scheduling semantics

- Use ISO dates, inclusive at both ends. EW means England and Wales, SC Scotland, NI Northern Ireland. Each of up to eight stages consumes 1–20 working days. Join divisions with `+` when all must be open. One stage ends before the next begins, with at most one unit of work per date.
- `early` walks forward from release. `late` walks backward from the deadline. Taking the earliest eligible day never delays later work because stages are sequential and waiting is allowed. The reverse argument gives the latest workable release. `release_margin_days` is measured in calendar days, including weekends.
- Both walks report stage boundaries, weekend counts and blocked weekdays with their responsible divisions. A walk that reaches the edge of the snapshot reports `OUT_OF_COVERAGE` instead of inventing dates. For endpoints inside the snapshot a failed forward walk conclusively misses the deadline. Invalid inputs and unknown snapshots have separate statuses.

## Consensus and state

`capture("2026")` is the only write. Every validator independently fetches the [GOV.UK bank holiday feed](https://www.gov.uk/bank-holidays.json) and reconstructs the normalized date sets for 2026 and 2027. Exact comparison covers every included date. Event ordering, titles and editorial notes have no scheduling effect. Missing divisions, duplicate fields or dates, malformed dates and obvious truncation fail closed. Each division must supply 8–30 holidays with entries in January and December for each year.

The content ID covers schema, source, first year and sorted dates. A revised capture can change `latest_calendar(first_year)`. Pin an ID in a dependent contract for repeatable results. Anyone may capture a new version. The feed remains a single source and the coverage checks cannot detect all omissions. This model assumes weekend closures and published bank holidays only. It has no local shift, cut-off or transit-time data.

The [date fixture](tests/dates.json) contains public sector information from [GOV.UK](https://www.gov.uk/bank-holidays) licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

## Run the tests

Use Python 3.12 in a fresh virtual environment. The simulator uses controlled HTTP fixtures. The first run needs network access to obtain the pinned SDK.

~~~sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
GENVM_VERSION=v0.2.16 genvm-lint check contracts/relay_window.py
python -m pytest -q
~~~

The 29 cases include five-validator disagreement, version stability, a cross-year handoff, a comparison against independent enumeration for 68 release/deadline pairs and malformed feeds. The Windows fixture defers cleanup of an open simulator input file. After a rejected vote the rollback check reads the restored storage root directly because GLSim 0.29.2 retains the original Python proxy.
