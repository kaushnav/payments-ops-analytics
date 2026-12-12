-- One row per transfer. The raw feed sends some events twice, and some completion
-- timestamps are earlier than creation (clock skew). Both are handled here and counted in tests.
with deduped as (
    select *, row_number() over (partition by transfer_id order by created_at) as rn
    from {{ source('raw', 'synthetic_transfers') }}
)
select
    transfer_id,
    customer_id,
    created_at,
    cast(created_at as date)                                    as created_date,
    corridor,
    split_part(corridor, '-', 1)                                as source_currency,
    split_part(corridor, '-', 2)                                as target_currency,
    payment_method,
    partner_route,
    amount_eur,
    fee_eur,
    status,
    failure_reason,
    case when completed_at >= created_at then completed_at end  as completed_at,
    completed_at < created_at                                   as has_clock_skew,
    case when completed_at >= created_at
         then date_diff('minute', created_at, completed_at) / 60.0 end as delivery_hours,
    flagged_for_review
from deduped
where rn = 1
