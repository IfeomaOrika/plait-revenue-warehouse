"""Step 3: verify the join before a single dbt model is written.

The Project 5 output was built to be merge-ready against the Project 3 account
table. "Built to be" and "is" are different claims. This checks the second one.

Counts rows in, counts rows out, and fails loudly on fan-out. If the join
multiplies rows, that gets caught here rather than three models deep.

Run:  python scripts/test_join.py
"""

from __future__ import annotations

import os
import sys

import psycopg2
from dotenv import load_dotenv

# The join key is the domain, not the slug.
#
# Project 3 sets plait_account_id to the company's email domain, because that
# is the only identifier that survives a regeneration of the event data. The
# Project 5 slug (foxglove) and its domain (foxglove.dev) are both in the
# external table; the domain is the one that matches.
LEFT_KEY = "plait_account_id"   # raw.hubspot_companies -> a domain
RIGHT_KEY = "domain"            # raw.external_intent   -> the same domain

failures: list[str] = []


def check(label: str, passed: bool, detail: str = "") -> None:
    print(f"{'ok   ' if passed else 'FAIL '} {label}{('  ' + detail) if detail else ''}")
    if not passed:
        failures.append(label)


def main() -> None:
    load_dotenv()
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        sys.exit("FAIL  DATABASE_URL not set in .env")

    conn = psycopg2.connect(db_url, connect_timeout=10)
    cur = conn.cursor()

    # --- row counts in -----------------------------------------------------
    cur.execute("SELECT count(*) FROM raw.hubspot_companies")
    n_hubspot = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM raw.external_intent")
    n_external = cur.fetchone()[0]
    print(f"      raw.hubspot_companies  {n_hubspot} rows")
    print(f"      raw.external_intent    {n_external} rows\n")

    # --- key quality -------------------------------------------------------
    cur.execute(f"SELECT count(*) FROM raw.hubspot_companies WHERE {LEFT_KEY} IS NULL")
    null_left = cur.fetchone()[0]
    check(f"every HubSpot company has a {LEFT_KEY}", null_left == 0,
          f"({null_left} null)" if null_left else "")

    # An external row without a domain is expected, not a defect. Project 5
    # could not resolve a homepage for it, so it has no fit score and no way
    # to be matched here. It is excluded from the join rather than counted
    # against it.
    cur.execute(f"SELECT count(*) FROM raw.external_intent WHERE {RIGHT_KEY} IS NULL")
    null_right = cur.fetchone()[0]
    print(f"      {null_right} external rows have no domain "
          f"(Project 5 could not resolve one; excluded from the join)")

    cur.execute(f"SELECT count(*) FROM (SELECT {LEFT_KEY} FROM raw.hubspot_companies "
                f"WHERE {LEFT_KEY} IS NOT NULL GROUP BY 1 HAVING count(*) > 1) d")
    dup_left = cur.fetchone()[0]
    check(f"{LEFT_KEY} is unique in HubSpot", dup_left == 0,
          f"({dup_left} duplicated values)" if dup_left else "")

    cur.execute(f"SELECT count(*) FROM (SELECT {RIGHT_KEY} FROM raw.external_intent "
                f"WHERE {RIGHT_KEY} IS NOT NULL GROUP BY 1 HAVING count(*) > 1) d")
    dup_right = cur.fetchone()[0]
    check(f"{RIGHT_KEY} is unique in external intent", dup_right == 0,
          f"({dup_right} duplicated values)" if dup_right else "")

    # --- the join itself ---------------------------------------------------
    # Left join: the HubSpot account table is canonical. An external row with no
    # HubSpot match is a data problem; a HubSpot row with no external match is
    # the expected No External Signal state.
    cur.execute(f"""
        SELECT count(*)
        FROM raw.hubspot_companies h
        LEFT JOIN raw.external_intent e ON h.{LEFT_KEY} = e.{RIGHT_KEY}
    """)
    n_joined = cur.fetchone()[0]
    print()
    check("join does not fan out", n_joined == n_hubspot,
          f"({n_hubspot} in -> {n_joined} out)")

    # --- coverage ----------------------------------------------------------
    cur.execute(f"""
        SELECT count(*)
        FROM raw.hubspot_companies h
        JOIN raw.external_intent e ON h.{LEFT_KEY} = e.{RIGHT_KEY}
    """)
    n_matched = cur.fetchone()[0]

    cur.execute(f"""
        SELECT count(*)
        FROM raw.external_intent e
        LEFT JOIN raw.hubspot_companies h ON h.{LEFT_KEY} = e.{RIGHT_KEY}
        WHERE h.{LEFT_KEY} IS NULL AND e.{RIGHT_KEY} IS NOT NULL
    """)
    n_orphan = cur.fetchone()[0]

    print(f"\n      matched              {n_matched} of {n_hubspot} HubSpot accounts")
    print(f"      unmatched in HubSpot {n_hubspot - n_matched}  (expected: No External Signal state)")
    check("no external rows orphaned", n_orphan == 0,
          f"({n_orphan} external accounts have no HubSpot company)")

    if n_orphan:
        cur.execute(f"""
            SELECT e.{RIGHT_KEY}, e.company_name
            FROM raw.external_intent e
            LEFT JOIN raw.hubspot_companies h ON h.{LEFT_KEY} = e.{RIGHT_KEY}
            WHERE h.{LEFT_KEY} IS NULL AND e.{RIGHT_KEY} IS NOT NULL
            ORDER BY 1 LIMIT 15
        """)
        print("\n      orphaned external accounts (first 15):")
        for acct, nm in cur.fetchall():
            print(f"        {acct}  {nm}")

    # --- what the matrix will actually have to work with -------------------
    cur.execute("""
        SELECT
          count(*) FILTER (WHERE plait_composite_score IS NOT NULL) AS internal_present,
          count(*) FILTER (WHERE plait_composite_score IS NULL)     AS internal_missing
        FROM raw.hubspot_companies
    """)
    internal_present, internal_missing = cur.fetchone()
    print(f"\n      internal score present   {internal_present}")
    print(f"      internal score missing   {internal_missing}")
    check("every account has an internal score", internal_missing == 0,
          f"({internal_missing} accounts would fall out of the matrix entirely)"
          if internal_missing else "")

    cur.execute(f"""
        SELECT count(*)
        FROM raw.hubspot_companies h
        JOIN raw.external_intent e ON h.{LEFT_KEY} = e.{RIGHT_KEY}
        WHERE e.external_intent_score IS NOT NULL
    """)
    print(f"      external score present   {cur.fetchone()[0]} (after the join)")

    cur.close()
    conn.close()

    print()
    if failures:
        print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
        print("Do not start writing dbt models until these are resolved.")
        sys.exit(1)
    print("Join verified. Safe to write staging models.")


if __name__ == "__main__":
    main()
