-- One row per transfer, enriched with customer attributes. Grain for all payment metrics.
select
    t.*,
    c.country          as customer_country,
    c.segment          as customer_segment,
    t.status = 'completed'                                  as is_completed,
    t.status = 'failed'                                     as is_failed,
    case when t.status = 'completed' then t.fee_eur else 0 end as revenue_eur
from {{ ref('stg_transfers') }} t
join {{ ref('stg_customers') }} c using (customer_id)
