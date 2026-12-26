-- Aggregate per-user simulation statistics in Postgres so GET /api/simulations/stats
-- does not pull every simulation's full result JSONB into serverless Python memory.
-- Uses exact Postgres numeric arithmetic (no float) and mirrors the Python fallback's
-- handling of missing/non-numeric JSON values (treated as 0). Amounts may be stored in
-- exponent form ("1E+5"), which is how Python prints some Decimal inputs.

create or replace function public.get_user_simulation_stats(p_user_id uuid)
returns table (
  total_count bigint,
  avg_monthly_installment text,
  avg_loan_duration_months integer,
  total_principal text,
  avg_down_payment text
)
language sql
stable
security invoker
set search_path = public
as $$
  with per_row as (
    select
      case
        when (result -> 'plan' ->> 'monthly_installment') ~ '^-?\d+(\.\d+)?([eE][+-]?\d+)?$'
          then (result -> 'plan' ->> 'monthly_installment')::numeric
        else 0::numeric
      end as monthly_installment,
      case
        when (result ->> 'loan_duration_months') ~ '^-?\d+$'
          then (result ->> 'loan_duration_months')::integer
        else 0
      end as loan_duration_months,
      case
        when (result ->> 'loan_principal') ~ '^-?\d+(\.\d+)?([eE][+-]?\d+)?$'
          then (result ->> 'loan_principal')::numeric
        else 0::numeric
      end as loan_principal,
      case
        when (result ->> 'down_payment') ~ '^-?\d+(\.\d+)?([eE][+-]?\d+)?$'
          then (result ->> 'down_payment')::numeric
        else 0::numeric
      end as down_payment
    from public.simulations
    where user_id = p_user_id
  )
  select
    count(*)::bigint as total_count,
    case when count(*) = 0 then null else round(avg(monthly_installment), 2)::text end as avg_monthly_installment,
    case when count(*) = 0 then null else (sum(loan_duration_months) / count(*))::integer end as avg_loan_duration_months,
    case when count(*) = 0 then null else round(sum(loan_principal), 2)::text end as total_principal,
    case when count(*) = 0 then null else round(avg(down_payment), 2)::text end as avg_down_payment
  from per_row;
$$;

revoke all on function public.get_user_simulation_stats(uuid) from public, anon, authenticated;
grant execute on function public.get_user_simulation_stats(uuid) to service_role;
