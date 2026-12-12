select case_id from {{ ref('fct_cases') }} where closed_at < created_at
