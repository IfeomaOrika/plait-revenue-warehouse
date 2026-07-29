"""Step 2: land both sources in the raw schema exactly as they arrive.

No transformation, no renaming, no type coercion. Every column is text.
Typing happens in dbt staging, where it is visible in version control and
a bad cast shows up as a failing test rather than a silently dropped value.

Sources:
  raw.hubspot_companies   <- HubSpot companies API (Project 3 output)
  raw.external_intent     <- accounts_merge_ready.csv (Project 5 output)

Run:  python scripts/load_raw.py
"""

from __future__ import annotations

import csv
import os
import sys

import psycopg2
import requests
from dotenv import load_dotenv
from psycopg2.extras import execute_values

HUBSPOT_API = "https://api.hubapi.com/crm/v3/objects/companies"

# Read exactly what Project 3 writes, plus the identity fields. Nothing else.
HUBSPOT_PROPERTIES = [
    "plait_account_id",
    "name",
    "domain",
    "plait_composite_score",
    "plait_lead_tier",
    "plait_routing_queue",
    "plait_signal_summary",
    "createdate",
    "hs_lastmodifieddate",
]

DEFAULT_CSV = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "plait-external-intent", "data", "output", "accounts_merge_ready.csv",
)


def fetch_hubspot_companies(token: str) -> list[dict]:
    """Page through every company. HubSpot returns 100 per page by default."""
    out: list[dict] = []
    after: str | None = None
    page = 0

    while True:
        params = {"limit": 100, "properties": ",".join(HUBSPOT_PROPERTIES)}
        if after:
            params["after"] = after

        resp = requests.get(
            HUBSPOT_API,
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=30,
        )
        if resp.status_code == 401:
            sys.exit("FAIL  HubSpot rejected the token (401). Check HUBSPOT_ACCESS_TOKEN.")
        if resp.status_code == 403:
            sys.exit(
                "FAIL  HubSpot returned 403. The private app is missing a scope; "
                "it needs crm.objects.companies.read.\n      " + resp.text[:300]
            )
        resp.raise_for_status()

        body = resp.json()
        out.extend(body.get("results", []))
        page += 1

        after = body.get("paging", {}).get("next", {}).get("after")
        if not after:
            break

    print(f"ok    HubSpot: {len(out)} companies over {page} page(s)")
    return out


def load_hubspot(cur, companies: list[dict]) -> None:
    cols = ["hubspot_id"] + HUBSPOT_PROPERTIES
    ddl_cols = ",\n    ".join(f'"{c}" text' for c in cols)

    cur.execute("DROP TABLE IF EXISTS raw.hubspot_companies")
    cur.execute(f"CREATE TABLE raw.hubspot_companies (\n    {ddl_cols},\n    _loaded_at timestamptz default now()\n)")

    rows = []
    for c in companies:
        props = c.get("properties", {})
        rows.append([c.get("id")] + [props.get(p) for p in HUBSPOT_PROPERTIES])

    execute_values(
        cur,
        f'INSERT INTO raw.hubspot_companies ({", ".join(chr(34)+c+chr(34) for c in cols)}) VALUES %s',
        rows,
    )
    print(f"ok    raw.hubspot_companies: {len(rows)} rows, {len(cols)} columns")


def load_external(cur, csv_path: str) -> None:
    if not os.path.exists(csv_path):
        sys.exit(f"FAIL  External intent CSV not found at {csv_path}")

    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        rows = list(reader)

    ddl_cols = ",\n    ".join(f'"{c}" text' for c in header)
    cur.execute("DROP TABLE IF EXISTS raw.external_intent")
    cur.execute(f"CREATE TABLE raw.external_intent (\n    {ddl_cols},\n    _loaded_at timestamptz default now()\n)")

    # Empty string is how csv gives us a blank cell. In the raw layer that is a
    # null, because "the pipeline wrote nothing here" and "the pipeline wrote an
    # empty string" are the same event and the distinction the project cares
    # about (unmeasured vs zero) is preserved either way.
    rows = [[v if v != "" else None for v in r] for r in rows]

    execute_values(
        cur,
        f'INSERT INTO raw.external_intent ({", ".join(chr(34)+c+chr(34) for c in header)}) VALUES %s',
        rows,
    )
    print(f"ok    raw.external_intent: {len(rows)} rows, {len(header)} columns")


def main() -> None:
    load_dotenv()

    db_url = os.getenv("DATABASE_URL")
    token = os.getenv("HUBSPOT_ACCESS_TOKEN")
    csv_path = os.getenv("EXTERNAL_INTENT_CSV", DEFAULT_CSV)

    if not db_url:
        sys.exit("FAIL  DATABASE_URL not set in .env")
    if not token:
        sys.exit("FAIL  HUBSPOT_ACCESS_TOKEN not set in .env")

    print(f"      external intent CSV: {csv_path}")

    companies = fetch_hubspot_companies(token)

    conn = psycopg2.connect(db_url, connect_timeout=10)
    with conn:
        with conn.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS raw")
            load_hubspot(cur, companies)
            load_external(cur, csv_path)
    conn.close()

    print("\nRaw load complete. Next: python scripts/test_join.py")


if __name__ == "__main__":
    main()
