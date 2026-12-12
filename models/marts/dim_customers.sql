-- One row per customer with activation and simple unit economics (revenue to date vs acquisition cost).
with rev as (
    select customer_id,
           count(*) filter (where is_completed) as completed_transfers,
           sum(revenue_eur)                     as revenue_to_date_eur
    from {{ ref('fct_transfers') }} group by 1
)
select
    c.*,
    f.first_transfer_at,
    f.first_transfer_flagged,
    f.first_transfer_at < c.signed_up_at + interval 24 hour        as activated_24h,
    coalesce(r.completed_transfers, 0)                              as completed_transfers,
    coalesce(r.revenue_to_date_eur, 0)                              as revenue_to_date_eur,
    coalesce(r.revenue_to_date_eur, 0) - c.acquisition_cost_eur     as contribution_to_date_eur
from {{ ref('stg_customers') }} c
left join {{ ref('int_customer_first_transfer') }} f using (customer_id)
left join rev r using (customer_id)
