"""Archive HubSpot companies that are not in the Project 5 company universe.

Project 3 used to generate invented companies. Those records are still in
HubSpot and will never match an external score, so they would sit in the
warehouse permanently in the No External Signal state, inflating every count
and every ratio in the mart.

This is a dry run by default. It prints what it would archive and stops.
Pass --apply to actually do it.

  python scripts/prune_stale_companies.py           # show what would go
  python scripts/prune_stale_companies.py --apply   # archive them

Archive, not delete: HubSpot keeps archived records for 90 days and they can
be restored from the UI. Nothing here is irreversible.
"""

from __future__ import annotations

import csv
import os
import sys

import requests
from dotenv import load_dotenv

API = "https://api.hubapi.com/crm/v3/objects/companies"

DEFAULT_CSV = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "plait-external-intent", "data", "output", "accounts_merge_ready.csv",
)


# Project 3 gives companies with no resolved homepage a placeholder domain
# under this suffix. They belong in the book — they are the No External Signal
# state — so they are kept, not pruned. Anything else that is neither a real
# Project 5 domain nor one of these is a leftover from an older run.
SYNTHETIC_DOMAIN_SUFFIX = "unresolved.example.com"


def real_domains(csv_path: str) -> set[str]:
    if not os.path.exists(csv_path):
        sys.exit(f"FAIL  Company universe not found at {csv_path}")
    with open(csv_path, newline="", encoding="utf-8") as fh:
        domains = {r["domain"] for r in csv.DictReader(fh) if r.get("domain")}
    if not domains:
        sys.exit(f"FAIL  No domains in {csv_path}. Refusing to archive everything.")
    return domains


def all_companies(token: str) -> list[dict]:
    out, after = [], None
    while True:
        params = {"limit": 100, "properties": "plait_account_id,name,domain"}
        if after:
            params["after"] = after
        r = requests.get(API, headers={"Authorization": f"Bearer {token}"},
                         params=params, timeout=30)
        r.raise_for_status()
        body = r.json()
        out.extend(body.get("results", []))
        after = body.get("paging", {}).get("next", {}).get("after")
        if not after:
            return out


def main() -> None:
    load_dotenv()
    token = os.getenv("HUBSPOT_ACCESS_TOKEN") or os.getenv("HUBSPOT_TOKEN")
    if not token:
        sys.exit("FAIL  HUBSPOT_ACCESS_TOKEN not set in .env")

    apply = "--apply" in sys.argv
    keep = real_domains(os.getenv("EXTERNAL_INTENT_CSV", DEFAULT_CSV))
    companies = all_companies(token)

    def is_current(c: dict) -> bool:
        acct = c["properties"].get("plait_account_id") or ""
        return acct in keep or acct.endswith(SYNTHETIC_DOMAIN_SUFFIX)

    stale = [c for c in companies if not is_current(c)]
    live = len(companies) - len(stale)

    print(f"      {len(companies)} companies in HubSpot")
    print(f"      {len(keep)} real domains in the Project 5 universe")
    print(f"      placeholders under {SYNTHETIC_DOMAIN_SUFFIX} are kept")
    print(f"      {live} current, {len(stale)} stale\n")

    if not stale:
        print("Nothing to archive.")
        return

    for c in stale:
        p = c["properties"]
        print(f"        {p.get('plait_account_id') or '(no account id)':<32} {p.get('name') or ''}")

    # A run that would wipe most of the book is far more likely to be a bad
    # CSV path than a real cleanup. Stop and make someone look.
    if len(stale) > len(companies) / 2:
        sys.exit(f"\nFAIL  That is over half the companies. Check the CSV path "
                 f"before running with --apply.")

    if not apply:
        print(f"\nDry run. Re-run with --apply to archive these {len(stale)}.")
        return

    ids = [c["id"] for c in stale]
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        r = requests.post(
            f"{API}/batch/archive",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"inputs": [{"id": cid} for cid in chunk]},
            timeout=30,
        )
        if r.status_code not in (202, 204):
            sys.exit(f"FAIL  Archive returned {r.status_code}: {r.text[:300]}")
        print(f"ok    archived {len(chunk)}")

    print(f"\nArchived {len(ids)}. {live} companies remain.")


if __name__ == "__main__":
    main()
