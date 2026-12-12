select
    customer_id,
    signed_up_at,
    cast(signed_up_at as date)      as signup_date,
    country,
    segment,
    acquisition_channel,
    acquisition_cost_eur,
    experiment_variant
from {{ source('raw', 'synthetic_customers') }}
