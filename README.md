# plait-revenue-warehouse

**Live page:** [ifeomaorika.github.io/plait-revenue-warehouse](https://ifeomaorika.github.io/plait-revenue-warehouse/)

A Postgres and dbt warehouse that combines two independent account scores into a
single sales-ready state, ranks accounts inside each state, and syncs the result
back to HubSpot company records.

---

<img width="1438" height="594" alt="image" src="https://github.com/user-attachments/assets/e05b0157-234c-44a5-b6e3-517c0c05d588" />


## The problem

Two scores had been living in two repos as two CSVs.

**Internal behaviour score** — from [what-sales-sees](../what-sales-sees): PostHog
event capture, Python enrichment, HubSpot scoring and routing. Tells you how
engaged an account is with the product.

**External intent score** — from [plait-external-intent](../plait-external-intent):
dated public job posts, homepage tech detection, public GitHub activity. Tells
you whether an account is showing market signal.

Neither one is much use to a rep on its own, and a rep should not have to open two spreadsheets and cross-reference them. This project is the layer that joins them.

## The argument

## Design Principle

**Two independent scores that measure different things should not be averaged.**

The internal score measures **product engagement**. 

The external score measures **market intent**. They answer different questions.

Consider these two accounts:

* **Account A:** Uses the product every day but shows no external buying signals.
* **Account B:** Barely uses the product but is hiring, adopting new tools, and showing strong external intent.

A weighted average gives both accounts a similar overall score, even though they require completely different sales actions.

Account A is an **expansion opportunity** because it is already engaged with the product.

Account B is an **outbound opportunity** because it has not adopted the product but is showing signs that it may be entering the market.

The warehouse therefore does not combine the scores into a single ranking. Instead, it places each account into a **sales state** based on the combination of its internal and external signals. Accounts are then ranked **within** each state, allowing sales teams to prioritise opportunities without losing the distinction between different buying situations.

## The Five States

Every account belongs to one of five sales states based on the combination of its internal engagement and external market intent.

The state describes **the recommended sales action**, not simply where the account sits on a scoring scale.

| State                  | Internal | External     | Sales Action                                                                                      |
| ---------------------- | -------- | ------------ | ------------------------------------------------------------------------------------------------- |
| **Priority Outreach**  | High     | High         | Active in the product and showing strong market intent. Contact immediately.                      |
| **Expansion Play**     | High     | Low          | Already engaged with the product. Focus on expansion or upgrade conversations.                    |
| **Outbound Play**      | Low      | High         | Limited product usage but strong external buying signals. Prospect proactively.                   |
| **Hold**               | Low      | Low          | Neither signal suggests immediate sales action. Monitor rather than prioritise.                   |
| **No External Signal** | Any      | Not measured | Insufficient external data to classify market intent. Prioritise using internal engagement alone. |

### Why "No External Signal" Exists

An account with no external score is **unmeasured**, not **low intent**.

For 23 of the 79 companies, the external pipeline could not resolve a company homepage, so no external signals could be collected. Assigning these companies a score of zero would incorrectly classify them as low intent.

The warehouse preserves this distinction by storing the external score as `NULL` rather than `0`. In HubSpot, the field remains blank, allowing sales teams to distinguish between **"no signal"** and **"low signal"** when filtering accounts.

---

## Threshold Selection

Every threshold is defined centrally in `dbt_project.yml`, ensuring that every model uses the same values.

Rather than choosing arbitrary cut-offs, thresholds were selected by analysing the score distributions and identifying natural breaks that separated high- and low-signal accounts while keeping each state practically useful for sales.

| Threshold      | Value | Result                                                                                       |
| -------------- | ----: | -------------------------------------------------------------------------------------------- |
| Internal Score |    60 | Separates engaged from less-engaged accounts                                                 |
| External Score |    30 | Identifies the strongest third of externally scored companies                                |
| Fit Score      |    20 | Separates companies with a deliberate GTM stack from those with only basic analytics tooling |

The supporting analysis is generated by `scripts/profile_scores.py`, which profiles the score distributions and evaluates candidate thresholds.

---

## Ranking Within States

Accounts are ranked **within their sales state**, not across the entire account book.

A global ranking would immediately undo the purpose of the state model by reducing every account to a single ordered list.

Instead, each state is ordered using the signal most relevant to that sales motion.

| State                  | Ranked By      | Reason                                                        |
| ---------------------- | -------------- | ------------------------------------------------------------- |
| **Priority Outreach**  | Internal Score | Product engagement determines urgency.                        |
| **Expansion Play**     | Internal Score | Existing engagement drives expansion opportunities.           |
| **Outbound Play**      | External Score | External intent is the qualifying signal.                     |
| **Hold**               | Internal Score | Least-cold accounts appear first if the queue is ever worked. |
| **No External Signal** | Internal Score | Internal engagement is the only available measure.            |

Where accounts share the same score, `account_key` provides a deterministic tie-break so rankings remain stable across repeated pipeline runs.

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
