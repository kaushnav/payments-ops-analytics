-- Known raw-data defect: the same transfer event delivered twice. stg_transfers keeps one copy.
{{ config(severity='warn') }}
select transfer_id, count(*) from {{ source('raw', 'synthetic_transfers') }} group by 1 having count(*) > 1
