with source as (

    select * from {{ source('raw', 'reconciling_items') }}

)

select
    cast(month_end as date) as month_end,
    nullif(trim(item_type), '') as item_type,
    nullif(trim(ref_type), '') as ref_type,
    nullif(trim(ref_id), '') as ref_id,
    cast(gl_date as date) as gl_date,
    cast(bank_date as date) as bank_date,
    cast(amount_cents as bigint) as amount_cents,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
