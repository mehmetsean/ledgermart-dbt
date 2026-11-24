select
    vendor_id,
    vendor_name,
    category,
    terms_days
from {{ ref('stg_vendors') }}
