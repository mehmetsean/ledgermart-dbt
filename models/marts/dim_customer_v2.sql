select
    customer_id,
    customer_name,
    terms_days as payment_terms_days
from {{ ref('stg_customers') }}
