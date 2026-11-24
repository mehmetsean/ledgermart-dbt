with source as (

    select * from {{ source('raw', 'customers') }}

)

select
    nullif(trim(customer_id), '') as customer_id,
    nullif(trim(customer_name), '') as customer_name,
    cast(terms_days as bigint) as terms_days,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
