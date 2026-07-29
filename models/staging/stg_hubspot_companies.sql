-- The canonical account table. One row per company in the CRM.
--
-- Typing happens here rather than at load time so that a cast which cannot
-- succeed shows up as a failing dbt test against a readable model, instead of
-- as a value quietly dropped by a Python loader.

with source as (

    select * from {{ source('raw', 'hubspot_companies') }}

),

renamed as (

    select
        hubspot_id,

        -- The email domain. Named account_key rather than account_id to make it
        -- obvious downstream that this is a domain and not the Project 5 slug -
        -- the two are easy to confuse and only one of them joins.
        plait_account_id                            as account_key,

        name                                        as company_name,
        domain                                      as company_domain,

        plait_composite_score::numeric              as internal_score,
        plait_lead_tier                             as lead_tier,
        plait_routing_queue                         as routing_queue,
        plait_signal_summary                        as signal_summary,

        createdate::timestamptz                     as created_at,
        hs_lastmodifieddate::timestamptz            as hubspot_updated_at,
        _loaded_at

    from source

)

select * from renamed
