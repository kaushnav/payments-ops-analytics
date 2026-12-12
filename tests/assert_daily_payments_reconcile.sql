-- The daily aggregate must contain every transfer exactly once.
select a.n as daily_total, b.n as transfer_total
from (select sum(transfers) as n from {{ ref('fct_daily_payments') }}) a,
     (select count(*) as n from {{ ref('fct_transfers') }}) b
where a.n <> b.n
