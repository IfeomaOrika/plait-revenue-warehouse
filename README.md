# plait-revenue-warehouse

A Postgres and dbt warehouse that combines two independent account scores into a
single sales-ready state, ranks accounts inside each state, and syncs the result
back to HubSpot company records.

The sixth project in a go-to-market data stack built around Plait, a fictional
self-serve analytics product. Plait is the only fictional element. Every
pipeline, transformation, API call and data source is real.

---

## The problem

Two scores had been living in two repos as two CSVs.

**Internal behaviour score** — from [what-sales-sees](../what-sales-sees): PostHog
event capture, Python enrichment, HubSpot scoring and routing. Tells you how
engaged an account is with the product.

**External intent score** — from [plait-external-intent](../plait-external-intent):
dated public job posts, homepage tech detection, public GitHub activity. Tells
you whether an account is showing market signal.

Sales cannot act on two CSVs in two places. That is what this project fixes.

## The argument

**Two independent scores that mean different things should not be averaged.**

High internal with low external and low internal with high external need
different sales actions. One is an expansion conversation with someone already
inside the product. The other is cold outbound to a company showing market
intent but no product engagement. A weighted average puts both near the middle
of one ranked list and destroys the exact distinction that makes combining the
scores worth doing.

So accounts land in a matrix, not on a single axis.

## The five states

| State | Internal | External | What it means | Accounts |
|---|---|---|---|---|
| Priority Outreach | high | high | Using the product and showing market signal | 11 |
| Expansion Play | high | low | Engaged with the product, no external trigger | 21 |
| Outbound Play | low | high | Market signal without product engagement | 7 |
| Hold | low | low | Neither signal present | 17 |
| No External Signal | any | not measured | External pipeline found nothing to measure | 23 |

Labels name the action, not the coordinates. A rep reading a HubSpot record
should not have to work out which quadrant is which.

### Why the fifth state is not optional

23 of 79 accounts have no external score, because the external pipeline could
not resolve a homepage for them and therefore never measured fit.

They are unmeasured, not cold. Writing zero for them would push them into Hold
alongside genuinely uninterested accounts and would make the model claim
something the data does not support.

In the warehouse this is a `null`. In HubSpot the property is left blank, not set
to zero. HubSpot filters blank and `0` differently, so the distinction survives
into how sales actually segments.

There is a dbt test asserting that no account carries an external score of
exactly zero, and another asserting that every unmeasured account is in the fifth
state and nothing else is.

## Thresholds

Every threshold lives in `dbt_project.yml` as a var, with its derivation in a
comment beside it. One place to read them all, and no way to change one model and
miss another.

Each was chosen by finding a gap in the actual distribution that is wide relative
to typical spacing, then checking that the resulting split does not leave a state
nearly empty or push most of the book into "high". `scripts/profile_scores.py`
prints the evidence.

| Threshold | Value | Gap it sits in | Split |
|---|---|---|---|
| Internal score | 60 | 14 points, between 65 and 51 | 42 high / 37 low |
| External score | 30 | 2.0 points, between 31.8 and 29.8 — 3.3× median | 18 of 56 scored high |
| Fit sub-signal | 20 | 25 points, between 33.3 and 8.3 — 42× median | 10 of 56 |

**Internal at 60.** The distribution is heavily quantised: 25 accounts sit at
exactly 100 and 25 at exactly 35, so the median gap between adjacent scores is
zero and the usual gap-ratio test says nothing. Measured against distinct values
instead — 17 of them across an 85-point range, so roughly 5.3 apart — the
14-point gap between 65 and 51 is the widest by a factor of 2.6. Any value from
52 to 64 produces the identical split; 60 is the readable one.

**External at 30.** A cutoff of 20 is better on the numbers: a wider gap (2.6)
and an even 28/28 split. 30 was chosen anyway, because "high external intent"
describing half of every scored account claims less than describing the top
third, and 18 accounts is a workable outbound list. That is a judgement about
what the label should mean, not a statistical one, and it should be read as such.

**Fit at 20.** Marks the break between companies running a deliberate GTM or
analytics stack and companies running Google Analytics and nothing else. Used for
reporting, not for state assignment.

## Ranking

**Rank within state. Not globally.**

A single global rank re-collapses the matrix into one ordered list, which is the
exact thing the matrix exists to avoid. Give every account one number from 1 to
79 and a rep reads the number and ignores the state, at which point the project
has argued for a structure and then discarded it.

**Rank 1 in Outbound Play and rank 1 in Priority Outreach are not comparable.**
They are the tops of two different queues requiring two different actions.

Each state is ordered by the signal that qualified the account for it:

| State | Ordered by | Why |
|---|---|---|
| Priority Outreach | internal | Already engaged; depth of engagement leads |
| Expansion Play | internal | The only signal present that matters |
| Outbound Play | external | Product engagement is low by definition |
| Hold | internal | Least-cold first, if anyone works the list |
| No External Signal | internal | The only signal measured |

Ties break on `account_key`. The internal score is heavily quantised — 25
accounts share the value 100 — so without a deterministic tiebreak ranks would
reshuffle on every run and nothing downstream could be compared across syncs.

## Stack

**Postgres on Neon free tier.** Chosen over DuckDB because this is a real
persistent server that a sync job writes to while another process reads from it.
DuckDB would have worked as an analytical engine but would have needed a caveat
in this README about the architecture, and the caveat was the thing worth
avoiding.

**dbt-core**, not dbt Cloud. Zero budget throughout, and the models should be
readable in the repo without an account.

**Hand-rolled Python sync** to HubSpot. No paid reverse-ETL tool. The same
constraint has held across all six projects.

```mermaid
flowchart LR
    A[HubSpot companies<br/>Project 3] --> C[raw schema]
    B[accounts_merge_ready.csv<br/>Project 5] --> C
    C --> D[staging<br/>cast and rename]
    D --> E[intermediate<br/>join + state matrix]
    E --> F[marts<br/>within-state rank]
    F --> G[HubSpot<br/>4 properties]
```

### Schema layout

| Schema | Materialisation | Contents |
|---|---|---|
| `raw` | tables | Both sources exactly as they arrive. All text. |
| `analytics_staging` | views | `stg_hubspot_companies`, `stg_external_intent` |
| `analytics_intermediate` | views | `int_account_state` |
| `analytics_marts` | table | `account_priority` |

Typing happens in staging rather than at load time, so a cast that cannot succeed
surfaces as a failing dbt test against a readable model instead of a value
quietly dropped by a Python loader.

## HubSpot fields

Four properties on the company object. The `plait_` prefix groups them in the
property list and makes it obvious they are pipeline-written rather than
rep-entered.

| Property | Type | Notes |
|---|---|---|
| `plait_external_score` | number | Blank when unmeasured. Never zero. |
| `plait_account_state` | dropdown | Five options |
| `plait_account_rank` | number | Rank within state, not global |
| `plait_score_updated_at` | date | So a stale sync is visible in the record |

**There is deliberately no `plait_internal_score`.** Project 3 already writes
`plait_composite_score`, which holds exactly that number. Two properties on the
same object, written by two different pipelines, that must always agree, will
eventually disagree — and nobody will know which one is right. The warehouse
reads `plait_composite_score` and writes back only what is new.

The join key is `plait_account_id`, which Project 3 sets to the company's email
domain. That is the only identifier that survives a regeneration of the
underlying event data.

## Running it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # add DATABASE_URL and HUBSPOT_ACCESS_TOKEN

python scripts/check_connection.py        # prove the warehouse is reachable
python scripts/load_raw.py                # land both sources in raw
python scripts/test_join.py               # verify the join before modelling
python scripts/profile_scores.py          # distributions and candidate cutoffs

python scripts/write_dbt_profile.py       # generate profiles.yml from DATABASE_URL
dbt deps --profiles-dir .
dbt build --profiles-dir .                # 4 models, 26 tests

python scripts/sync_to_hubspot.py         # dry run
python scripts/sync_to_hubspot.py --apply # write
```

Both write scripts are dry-run by default. `scripts/prune_stale_companies.py`
archives CRM companies that are no longer in the source universe, and refuses to
run if that would be more than half the book.

`check_connection.py` deliberately creates and drops a throwaway schema rather
than only reading. A read-only check passes and then the raw load fails on
permissions, which is an annoying way to find out.

## What the build brief got wrong

The brief for this project was written against an earlier run of the external
pipeline. Almost none of its numbers survived contact with the real data. Build
step 3 — verify the join before writing a single model — is what caught it.

**The two projects had zero overlap.** The brief stated the external output was
"merge-ready with join keys matching the Project 3 account table". It was not.
Project 3 invented its companies (`twobitstudio.com`, plus a `uuid4` company id
that regenerated every run); Project 5 collects real ones from Hacker News job
posts. Zero of 32 accounts matched, and no threshold or model change fixes that.
Fixed by seeding Project 3's company universe from Project 5's output and keying
companies on a stable slug.

**The coverage story was a CLI flag.** The brief argued at length that 61 of 80
accounts had no external score, and that absence of signal is not evidence of low
intent. The principle is right and it is why the fifth state exists. But the
actual cause was `--enrich-limit 25` on the last pipeline run: 54 accounts were
never looked at. A full run scores 56 of 79, and the 23 that remain unscored are
genuinely unmeasurable. The argument now describes the data instead of describing
a flag.

**An external cutoff of 60 was impossible.** The brief cited a twelve-point gap
between 66.3 and 54.0. No such gap exists. The full-run maximum is 57.6, so a
cutoff at 60 would have emptied two of the five states.

**A fit line of 58 did not mark what the brief said it marked.** The claim was
that it separates competitor-analytics users from everyone else. Those accounts
score 50.0 to 53.3 — *below* 58 — and two accounts running Segment and HubSpot
score 78.3 above them. The boundary was real; the description was wrong.

**The correlation finding was backwards.** The brief reported timing weighted at
55% but correlating only 0.46 with the composite, and fit weighted at 30%
correlating 0.87, and concluded that fit was doing more work than the weights
implied. On the full 56-account run:

| Signal | Weight | Brief claimed | Actual |
|---|---|---|---|
| Timing | 55% | r = 0.46 | **r = 0.81** |
| Fit | 30% | r = 0.87 | **r = 0.46** |
| Maturity | 15% | — | r = 0.36 (n=21) |

Reversed. The heaviest-weighted signal correlates most strongly, which is what
the weights were chosen to do. The brief's finding was an artifact of a
17-account sample. The decision not to reweight stands — but it now stands
because the weights are working, not because changing them would be
unfalsifiable.

**A silent auth failure looked like a coverage note.** `enrich_github.py` in
Project 5 returns `False` on any non-200, so an invalid token is
indistinguishable from "no such org". A run with a bad token printed
`found orgs for 0/79 (partial coverage by design)` and dropped 15% of the
composite without saying so. Worth fixing upstream: a bad token should be loud.

**PostHog never forgets.** The sync read a 90-day event window with no run
filter, so four generations of test cohort came back at once and a 79-company
book became 131. Every event now carries a `dataset_version`; the sync reads the
newest and reports what it ignored.

## Limits

**Internal behaviour data is synthetic.** Project 3 generates it. Company
identities and every external signal are real, so this warehouse combines one
real input with one synthetic one. The mechanism is what is being demonstrated;
the internal numbers should be read as illustrative rather than as measurements
of the named companies.

**Firmographic size bands are synthetic too.** The external pipeline carries no
headcount data, so Project 3 assigns a size band by persona. It says nothing
about the real company.

**79 accounts is small.** Every threshold here was chosen against a set that
size, and a different snapshot could move them.

**The internal score is coarse.** 25 accounts at exactly 100 and 25 at exactly
35 out of 79. A matrix whose internal axis is that quantised carries less
information than a clean 42/37 split suggests, and the tie-break on
`account_key` is doing real work.

**Timing signal is clustered.** Many accounts draw their timing signal from the
same monthly Hacker News thread, which compresses variance in that dimension.
A larger and more diverse job-posting sample is the fix, not a different weight.

**GitHub coverage is biased.** It skews toward dev-tool and technical companies,
because that is who posts on Hacker News. Against a normal B2B list, expect much
lower coverage.

## Repo layout

```
models/
  staging/        _sources.yml, stg_hubspot_companies.sql, stg_external_intent.sql
  intermediate/   int_account_state.sql
  marts/          account_priority.sql, _marts.yml
tests/            three singular tests on the null-versus-zero invariant and rank density
scripts/
  check_connection.py         prove the warehouse is reachable and writable
  load_raw.py                 land both sources, untransformed
  test_join.py                verify the join before modelling
  profile_scores.py           distributions and candidate cutoffs
  write_dbt_profile.py        generate profiles.yml from DATABASE_URL
  prune_stale_companies.py    archive CRM companies no longer in the source universe
  sync_to_hubspot.py          write the mart back to HubSpot
dbt_project.yml               every threshold, with its derivation
```
