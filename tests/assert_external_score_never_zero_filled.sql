-- The fifth state only means something if a missing external score stays
-- missing. If any account carries an external score of exactly zero, something
-- upstream has coalesced a null and the distinction the model is built on is
-- gone.
--
-- Project 5 emits a score only where it finds real signal, and the lowest real
-- value observed is 4.2. A literal zero is therefore a bug, not a measurement.

select
    account_key,
    external_score,
    account_state
from {{ ref('account_priority') }}
where external_score = 0
