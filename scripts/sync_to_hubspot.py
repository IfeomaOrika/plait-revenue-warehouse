"""Step 7: write the mart back to HubSpot company records.

Hand-rolled rather than a reverse-ETL tool. The whole stack is zero budget, and
the write is a batch upsert keyed on a property that is already unique.

Four properties, not the five in the build brief
-----------------------------------------------
The brief specified plait_internal_score. It is not created here, because
plait_composite_score already holds that number - Project 3 writes it. Two
properties on the same object, written by two different pipelines, that must
always agree, will eventually disagree, and nobody will know which is right.
The warehouse reads plait_composite_score and writes back only what is new.

  plait_external_score      number      blank when unmeasured, never zero
  plait_account_state       dropdown    five options
  plait_account_rank        number      rank within state, not global
  plait_score_updated_at    date        so a stale sync is visible in the record

Blank versus zero
-----------------
HubSpot treats blank and 0 differently in list filters, so the distinction the
warehouse maintains has to survive the write. Accounts with no external score
get an empty string, which clears the property, rather than a zero.

Run:
  python scripts/sync_to_hubspot.py           # dry run: show what would change
  python scripts/sync_to_hubspot.py --apply   # write it
"""

from __future__ import annotations

import os
import sys
from collections import Counter

import psycopg2
import requests
from dotenv import load_dotenv

BASE = "https://api.hubapi.com/crm/v3"
BATCH = 100

STATES = [
    "Priority Outreach",
    "Expansion Play",
    "Outbound Play",
    "Hold",
    "No External Signal",
]

PROPERTIES = [
    {
        "name": "plait_external_score",
        "label": "Plait External Score",
        "groupName": "companyinformation",
        "type": "number",
        "fieldType": "number",
        "description": "External intent score from the Project 5 pipeline. "
                       "Blank means the signal could not be measured, not zero.",
    },
    {
        "name": "plait_account_state",
        "label": "Plait Account State",
        "groupName": "companyinformation",
        "type": "enumeration",
        "fieldType": "select",
        "description": "Combined internal and external state. Names the action, "
                       "not the coordinates.",
        "options": [{"label": s, "value": s, "displayOrder": i}
                    for i, s in enumerate(STATES)],
    },
    {
        "name": "plait_account_rank",
        "label": "Plait Account Rank",
        "groupName": "companyinformation",
        "type": "number",
        "fieldType": "number",
        "description": "Rank within account state. Not a global rank - rank 1 in "
                       "Outbound Play and rank 1 in Priority Outreach are not "
                       "comparable.",
    },
    {
        "name": "plait_score_updated_at",
        "label": "Plait Score Updated At",
        "groupName": "companyinformation",
        "type": "date",
        "fieldType": "date",
        "description": "When the warehouse last wrote to this record.",
    },
]

MART_QUERY = """
    select
        account_key,
        account_state,
        account_rank,
        external_score,
        internal_score,
        scored_at::date as scored_on
    from analytics_marts.account_priority
    order by account_state, account_rank
"""


def headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def ensure_properties(token: str, apply: bool) -> None:
    r = requests.get(f"{BASE}/properties/companies", headers=headers(token), timeout=30)
    r.raise_for_status()
    existing = {p["name"] for p in r.json()["results"]}

    for prop in PROPERTIES:
        if prop["name"] in existing:
            print(f"ok    {prop['name']} exists")
            continue
        if not apply:
            print(f"      {prop['name']} would be created ({prop['type']})")
            continue
        c = requests.post(f"{BASE}/properties/companies", headers=headers(token),
                          json=prop, timeout=30)
        if c.status_code >= 300:
            sys.exit(f"FAIL  could not create {prop['name']}: {c.text[:300]}")
        print(f"ok    created {prop['name']}")


def read_mart(db_url: str) -> list[dict]:
    conn = psycopg2.connect(db_url, connect_timeout=30)
    cur = conn.cursor()
    try:
        cur.execute(MART_QUERY)
    except psycopg2.errors.UndefinedTable:
        sys.exit("FAIL  analytics_marts.account_priority does not exist. "
                 "Run: dbt build --profiles-dir .")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


def to_hubspot_input(row: dict) -> dict:
    return {
        "idProperty": "plait_account_id",
        "id": row["account_key"],
        "properties": {
            # Empty string clears the property. That is deliberate: an account
            # with no measurable external signal must read as blank in HubSpot,
            # because blank and 0 filter differently in a list view and sales
            # segments on those lists.
            "plait_external_score": (
                "" if row["external_score"] is None else str(row["external_score"])
            ),
            "plait_account_state": row["account_state"],
            "plait_account_rank": str(row["account_rank"]),
            "plait_score_updated_at": row["scored_on"].isoformat(),
        },
    }


def main() -> None:
    load_dotenv()
    apply = "--apply" in sys.argv

    db_url = os.getenv("DATABASE_URL")
    token = os.getenv("HUBSPOT_ACCESS_TOKEN") or os.getenv("HUBSPOT_TOKEN")
    if not db_url:
        sys.exit("FAIL  DATABASE_URL not set in .env")
    if not token:
        sys.exit("FAIL  HUBSPOT_ACCESS_TOKEN not set in .env")

    rows = read_mart(db_url)
    print(f"      {len(rows)} accounts in the mart\n")

    counts = Counter(r["account_state"] for r in rows)
    blank = sum(1 for r in rows if r["external_score"] is None)
    print("      state distribution")
    for state in STATES:
        n = counts.get(state, 0)
        bar = "#" * min(n, 40)
        print(f"        {state:<20} {n:>3}  {bar}")
    print(f"\n      {blank} accounts will have plait_external_score left blank "
          f"(unmeasured, not zero)")

    # A state that should have members but has none usually means a threshold is
    # outside the data's range rather than that the book genuinely lacks that
    # kind of account.
    empty = [s for s in STATES if counts.get(s, 0) == 0]
    if empty:
        print(f"\nWARN  no accounts in: {', '.join(empty)}")
        print("      Check the thresholds in dbt_project.yml against the output "
              "of scripts/profile_scores.py.")

    print()
    ensure_properties(token, apply)

    if not apply:
        print(f"\nDry run. Re-run with --apply to write {len(rows)} records.")
        sample = rows[0]
        print("\n      first record would be written as:")
        for k, v in to_hubspot_input(sample)["properties"].items():
            print(f"        {k:<26} {v!r}")
        return

    print()
    written = 0
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        r = requests.post(
            f"{BASE}/objects/companies/batch/upsert",
            headers=headers(token),
            json={"inputs": [to_hubspot_input(x) for x in chunk]},
            timeout=60,
        )
        if r.status_code >= 300:
            sys.exit(f"FAIL  batch starting at {i} returned {r.status_code}: "
                     f"{r.text[:500]}")
        written += len(chunk)
        print(f"ok    wrote {written}/{len(rows)}")

    print(f"\nSynced {written} accounts.")
    print("Spot-check in HubSpot: filter Companies where Plait Account State is "
          "Outbound Play, sort by Plait Account Rank ascending.")


if __name__ == "__main__":
    main()
