-- Assign each account to one of five states.
--
-- Why a matrix and not a weighted average
-- ---------------------------------------
-- High internal with low external and low internal with high external need
-- different sales actions. One is an expansion conversation with someone
-- already using the product. The other is cold outbound to a company showing
-- market intent but no product engagement. A weighted average puts both near
-- the middle of one ranked list and destroys exactly the distinction that makes
-- the combined score worth computing.
--
-- Why there are five states and not four
-- --------------------------------------
-- 23 of 79 accounts have no external score at all, because Project 5 could not
-- resolve a homepage for them. They are not low-intent; they are unmeasured.
-- Coercing them to zero would put them in Hold alongside genuinely cold
-- accounts and would be a claim the data does not support.
--
-- Labels name the action, not the coordinates. A rep reading a CRM record
-- should not have to remember which quadrant is which.

with hubspot as (

    select * from {{ ref('stg_hubspot_companies') }}

),

external as (

    select * from {{ ref('stg_external_intent') }}
    -- Rows without a domain cannot join and are not scored. Excluding them here
    -- keeps the join one-to-one; they reach the mart through the HubSpot side,
    -- which is the canonical book.
    where account_key is not null

),

joined as (

    select
        h.account_key,
        h.hubspot_id,
        h.company_name,
        h.company_domain,
        h.internal_score,
        h.lead_tier,
        h.routing_queue,

        e.external_account_id,
        e.external_score,
        e.timing_score,
        e.fit_score,
        e.maturity_score,
        e.signals_used,
        e.tech_detected,
        e.open_role_count,
        e.github_org_found,
        e.collected_at                              as external_collected_at

    from hubspot h
    left join external e on h.account_key = e.account_key

),

classified as (

    select
        *,

        internal_score >= {{ var('internal_score_threshold') }}  as is_high_internal,

        -- Null-safe by construction: a null external score yields null here,
        -- not false, and the case expression below tests for the null first.
        external_score >= {{ var('external_score_threshold') }}  as is_high_external,

        fit_score      >= {{ var('fit_signal_threshold') }}      as has_gtm_stack,

        case
            when external_score is null
                then 'No External Signal'
            when internal_score >= {{ var('internal_score_threshold') }}
                 and external_score >= {{ var('external_score_threshold') }}
                then 'Priority Outreach'
            when internal_score >= {{ var('internal_score_threshold') }}
                 and external_score <  {{ var('external_score_threshold') }}
                then 'Expansion Play'
            when internal_score <  {{ var('internal_score_threshold') }}
                 and external_score >= {{ var('external_score_threshold') }}
                then 'Outbound Play'
            else 'Hold'
        end as account_state

    from joined

)

select * from classified
