with source as (

    select * from {{ source('raw', 'ap_invoices') }}

)

select
    nullif(trim(invoice_id), '') as invoice_id,
    nullif(trim(vendor_id), '') as vendor_id,
    nullif(trim(invoice_number), '') as invoice_number,
    cast(invoice_date as date) as invoice_date,
    cast(due_date as date) as due_date,
    cast(amount_cents as bigint) as amount_cents,
    nullif(trim(expense_account_id), '') as expense_account_id,
    nullif(trim(je_id), '') as je_id,
    nullif(trim(created_by), '') as created_by,
    nullif(trim(approved_by), '') as approved_by,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
