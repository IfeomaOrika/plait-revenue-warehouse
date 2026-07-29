"""Find the natural break in each score, so thresholds are derived not guessed.

The brief set an external cutoff and a fit line but never an internal one. This
prints the full sorted distribution of both scores, the gaps between adjacent
values, and what each candidate cutoff would do to the split.

A threshold is defensible when it sits in a gap that is wide relative to the
typical spacing, and when the resulting split is not so lopsided that one half
of the matrix is empty. Those two things pull against each other, so both are
printed and the choice is made in the open.

Run:  python scripts/profile_scores.py
"""

from __future__ import annotations

import os
import sys

import psycopg2
from dotenv import load_dotenv


def profile(label: str, values: list[float], total_accounts: int) -> None:
    vals = sorted((v for v in values if v is not None), reverse=True)
    n = len(vals)

    print(f"\n{'=' * 70}")
    print(f"{label}")
    print(f"{'=' * 70}")
    print(f"  {n} scored of {total_accounts} accounts")
    if not vals:
        print("  nothing to profile")
        return
    print(f"  range {min(vals):.1f} to {max(vals):.1f}")
    print(f"\n  {', '.join(f'{v:.1f}' for v in vals)}")

    gaps = [(vals[i] - vals[i + 1], vals[i], vals[i + 1], i + 1) for i in range(n - 1)]
    if not gaps:
        return

    sorted_gaps = sorted(g[0] for g in gaps)
    median_gap = sorted_gaps[len(sorted_gaps) // 2]
    print(f"\n  median gap between adjacent scores: {median_gap:.2f}")

    print(f"\n  candidate cutoffs, widest gaps first:")
    print(f"    {'gap':>6}  {'x typical':>9}  {'between':>15}  {'high half':>28}")
    for gap, above, below, n_above in sorted(gaps, key=lambda g: -g[0])[:8]:
        ratio = gap / median_gap if median_gap else float("inf")
        pct_scored = 100 * n_above / n
        pct_book = 100 * n_above / total_accounts
        verdict = ""
        if pct_scored < 10:
            verdict = "  <- too few, state nearly empty"
        elif pct_scored > 70:
            verdict = "  <- too many to call 'high'"
        print(f"    {gap:6.1f}  {ratio:8.1f}x  {above:6.1f} / {below:<6.1f}  "
              f"{n_above:3d} of {n} scored ({pct_scored:4.0f}%), "
              f"{pct_book:4.0f}% of book{verdict}")


def main() -> None:
    load_dotenv()
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        sys.exit("FAIL  DATABASE_URL not set in .env")

    conn = psycopg2.connect(db_url, connect_timeout=10)
    cur = conn.cursor()

    cur.execute("SELECT count(*) FROM raw.hubspot_companies")
    total = cur.fetchone()[0]

    cur.execute("""
        SELECT plait_composite_score::numeric
        FROM raw.hubspot_companies
        WHERE plait_composite_score IS NOT NULL
    """)
    internal = [float(r[0]) for r in cur.fetchall()]

    cur.execute("""
        SELECT e.external_intent_score::numeric
        FROM raw.hubspot_companies h
        JOIN raw.external_intent e ON h.plait_account_id = e.domain
        WHERE e.external_intent_score IS NOT NULL
    """)
    external = [float(r[0]) for r in cur.fetchall()]

    profile("INTERNAL  plait_composite_score, from Project 3", internal, total)
    profile("EXTERNAL  external_intent_score, from Project 5", external, total)

    # The four-state grid only exists where both signals are present. Everything
    # else is the fifth state by definition.
    cur.execute("""
        SELECT count(*)
        FROM raw.hubspot_companies h
        JOIN raw.external_intent e ON h.plait_account_id = e.domain
        WHERE e.external_intent_score IS NOT NULL
    """)
    both = cur.fetchone()[0]
    print(f"\n{'=' * 70}")
    print(f"  {both} accounts have both signals -> the four-state grid")
    print(f"  {total - both} have internal only    -> No External Signal")
    print(f"{'=' * 70}")

    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
