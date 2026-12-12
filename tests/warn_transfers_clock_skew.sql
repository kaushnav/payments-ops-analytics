-- Known raw-data defect: completion timestamp before creation. Warn, don't block.
{{ config(severity='warn') }}
select transfer_id from {{ ref('stg_transfers') }} where has_clock_skew
