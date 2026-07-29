-- Every account without an external score belongs in No External Signal, and
-- nothing else belongs there. This is the invariant that keeps an unmeasured
-- account from being ranked as though it were cold.

select
    account_key,
    external_score,
    account_state
from {{ ref('account_priority') }}
where (external_score is null and account_state <> 'No External Signal')
   or (external_score is not null and account_state = 'No External Signal')
