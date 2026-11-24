with source as (

    select * from {{ source('raw', 'vendors') }}

)

select
    nullif(trim(vendor_id), '') as vendor_id,
    nullif(trim(vendor_name), '') as vendor_name,
    nullif(trim(category), '') as category,
    cast(terms_days as bigint) as terms_days,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
