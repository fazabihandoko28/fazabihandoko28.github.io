create table public.hanz_g2_paper_plan (
    entry_session date primary key,
    exit_session date not null check (exit_session > entry_session),
    capture_id text not null unique references public.hanz_g2_point_in_time_archive (capture_id),
    planned_at timestamptz not null,
    recorded_at timestamptz not null default clock_timestamp(),
    tickers jsonb not null check (jsonb_array_length(tickers) between 1 and 5),
    hold_sessions smallint not null check (hold_sessions > 0),
    buy_fee_rate numeric not null check (buy_fee_rate >= 0 and buy_fee_rate < 1),
    sell_fee_rate numeric not null check (sell_fee_rate >= 0 and sell_fee_rate < 1),
    buy_slippage_rate numeric not null check (buy_slippage_rate >= 0 and buy_slippage_rate < 1),
    sell_slippage_rate numeric not null check (sell_slippage_rate >= 0 and sell_slippage_rate < 1),
    check (planned_at <= recorded_at),
    check (recorded_at < ((entry_session + time '09:00') at time zone 'Asia/Jakarta'))
);

create table public.hanz_g2_paper_result (
    entry_session date primary key references public.hanz_g2_paper_plan (entry_session),
    evaluated_at timestamptz not null,
    trades jsonb not null check (jsonb_array_length(trades) between 1 and 5)
);

alter table public.hanz_g2_paper_plan enable row level security;
alter table public.hanz_g2_paper_result enable row level security;
revoke all on table public.hanz_g2_paper_plan, public.hanz_g2_paper_result from public, anon, authenticated, service_role;
grant select, insert on table public.hanz_g2_paper_plan, public.hanz_g2_paper_result to service_role;
