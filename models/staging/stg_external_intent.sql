-- External intent signal, one row per company Project 5 collected.
--
-- The load step turned empty CSV cells into nulls. Nothing here converts a null
-- to a zero. That distinction is the whole point of the fifth state: a score of
-- zero says the pipeline looked and found nothing, a null says it could not
-- look. Writing zero here would push three quarters of the book into the low
-- external half and make the model claim something it cannot support.

with source as (

    select * from {{ source('raw', 'external_intent') }}

),

renamed as (

    select
        account_id                                  as external_account_id,

        -- The join key. Null where no homepage resolved.
        domain                                      as account_key,

        company_name                                as external_company_name,

        external_intent_score::numeric              as external_score,
        timing_score::numeric                       as timing_score,
        fit_score::numeric                          as fit_score,
        maturity_score::numeric                     as maturity_score,

        signals_used,
        tech_detected,
        github_org,

        open_role_count::int                        as open_role_count,

        -- Python's csv writer emits the strings 'True' and 'False'.
        (enriched      = 'True')                    as was_enriched,
        (needs_domain  = 'True')                    as needs_domain,
        (github_checked = 'True')                   as github_was_checked,
        (github_found  = 'True')                    as github_org_found,
        (domain_found  = 'True')                    as domain_was_found,

        collected_at::timestamptz                   as collected_at,
        _loaded_at

    from source

)

select * from renamed
