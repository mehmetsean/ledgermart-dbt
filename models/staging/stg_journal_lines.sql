with source as (

    select * from {{ source('raw', 'journal_lines') }}

)

select
    nullif(trim(line_id), '') as line_id,
    nullif(trim(je_id), '') as je_id,
    cast(line_no as bigint) as line_no,
    cast(posting_date as date) as posting_date,
    nullif(trim(period), '') as period,
    nullif(trim(account_id), '') as account_id,
    cast(debit_cents as bigint) as debit_cents,
    cast(credit_cents as bigint) as credit_cents,
    nullif(trim(memo), '') as memo,
    nullif(trim(source_type), '') as source_type,
    nullif(trim(source_id), '') as source_id,
    nullif(trim(created_by), '') as created_by,
    nullif(trim(approved_by), '') as approved_by,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
