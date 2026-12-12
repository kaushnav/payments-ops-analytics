-- One row per day, corridor, partner route and payment method.
select
    created_date                                         as day,
    corridor,
    partner_route,
    payment_method,
    count(*)                                             as transfers,
    count(*) filter (where is_completed)                 as completed_transfers,
    count(*) filter (where is_failed)                    as failed_transfers,
    count(*) filter (where flagged_for_review)           as flagged_transfers,
    sum(amount_eur)                                      as volume_eur,
    sum(revenue_eur)                                     as revenue_eur,
    sum(delivery_hours)                                  as delivery_hours_sum,
    count(delivery_hours)                                as delivered_transfers
from {{ ref('fct_transfers') }}
group by all
