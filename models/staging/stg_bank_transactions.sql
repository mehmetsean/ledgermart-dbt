with source as (

    select * from {{ source('raw', 'bank_transactions') }}

)

select
    nullif(trim(bank_txn_id), '') as bank_txn_id,
    cast(bank_date as date) as bank_date,
    cast(amount_cents as bigint) as amount_cents,
    nullif(trim(ref_type), '') as ref_type,
    nullif(trim(ref_id), '') as ref_id,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
