with source as (

    select * from {{ source('raw', 'labels') }}

)

select
    nullif(trim("table"), '') as table_name,
    nullif(trim(row_id), '') as row_id,
    nullif(trim(anomaly_type), '') as anomaly_type,
    nullif(trim(details), '') as details,
    cast(_loaded_at as timestamp) as loaded_at,
    cast(_source_sha256 as varchar) as source_sha256
from source
