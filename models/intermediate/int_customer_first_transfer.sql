-- First transfer per customer: the activation event used by the A/B test and unit economics.
select
    customer_id,
    min(created_at)                                   as first_transfer_at,
    arg_min(transfer_id, created_at)                  as first_transfer_id,
    arg_min(flagged_for_review, created_at)           as first_transfer_flagged
from {{ ref('stg_transfers') }}
group by 1
