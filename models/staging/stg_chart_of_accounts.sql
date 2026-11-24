with source as (

    select * from {{ source('raw', 'chart_of_accounts') }}

)

select
    nullif(trim(account_id), '') as account_id,
    nullif(trim(account_name), '') as account_name,
    nullif(trim(account_type), '') as account_type,
    nullif(trim(normal_balance), '') as normal_balance,
    nullif(trim(role), '') as role,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
