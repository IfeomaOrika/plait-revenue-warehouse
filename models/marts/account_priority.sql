-- The final account table. One row per company, with its state and its rank
-- inside that state.
--
-- Rank within state, not globally
-- -------------------------------
-- A single global rank re-collapses the matrix into one ordered list, which is
-- the exact thing the matrix exists to avoid. Give every account one number
-- from 1 to 79 and a rep reads the number and ignores the state, at which point
-- the project has argued for a structure and then thrown it away.
--
-- Rank 1 in Outbound Play and rank 1 in Priority Outreach are not comparable.
-- They are the top of two different queues requiring two different actions.
--
-- Each state is ordered by the signal that qualified the account for it:
--   Priority Outreach    internal  (already engaged; depth of engagement leads)
--   Expansion Play       internal  (the only signal present that matters)
--   Outbound Play        external  (product engagement is by definition low)
--   Hold                 internal  (least-cold first, if anyone works the list)
--   No External Signal   internal  (the only signal measured)
--
-- Ties are broken on account_key. The internal score is heavily quantised - 25
-- accounts share the value 100 - so without a deterministic tiebreak the ranks
-- would reshuffle on every run and nothing downstream could be compared across
-- syncs.

with states as (

    select * from {{ ref('int_account_state') }}

),

ranked as (

    select
        *,

        case account_state
            when 'Outbound Play' then external_score
            else internal_score
        end as ranking_score,

        row_number() over (
            partition by account_state
            order by
                case account_state
                    when 'Outbound Play' then external_score
                    else internal_score
                end desc nulls last,
                account_key
        ) as account_rank

    from states

)

select
    account_key,
    hubspot_id,
    company_name,
    company_domain,

    account_state,
    account_rank,
    ranking_score,

    internal_score,
    external_score,

    is_high_internal,
    is_high_external,
    has_gtm_stack,

    timing_score,
    fit_score,
    maturity_score,
    signals_used,
    tech_detected,
    open_role_count,
    github_org_found,

    lead_tier,
    routing_queue,
    external_account_id,
    external_collected_at,

    -- Stamped at build time so a stale sync is visible in the CRM record rather
    -- than having to be inferred.
    current_timestamp as scored_at

from ranked
