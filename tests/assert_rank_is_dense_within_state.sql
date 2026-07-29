-- Ranks must run 1..n inside each state with no gaps and no duplicates. A gap
-- means rows were lost between the intermediate model and the mart; a duplicate
-- means the tiebreak is not deterministic and ranks will move between runs.

with per_state as (

    select
        account_state,
        count(*)                    as accounts,
        count(distinct account_rank) as distinct_ranks,
        min(account_rank)            as lowest,
        max(account_rank)            as highest
    from {{ ref('account_priority') }}
    group by 1

)

select * from per_state
where lowest <> 1
   or highest <> accounts
   or distinct_ranks <> accounts
