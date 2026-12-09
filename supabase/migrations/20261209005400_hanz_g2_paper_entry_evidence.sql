create table public.hanz_g2_paper_entry (
    entry_session date not null references public.hanz_g2_paper_plan (entry_session),
    ticker text not null check (ticker ~ '^[A-Z0-9]{1,12}$'),
    open_price numeric not null check (open_price > 0 and open_price < 'Infinity'::numeric),
    chart_session date not null check (chart_session >= entry_session),
    chart_updated_at timestamptz not null,
    recorded_at timestamptz not null default clock_timestamp(),
    primary key (entry_session, ticker),
    check (chart_updated_at >= ((entry_session + time '16:15') at time zone 'Asia/Jakarta')),
    check (chart_updated_at <= recorded_at)
);

alter table public.hanz_g2_paper_entry enable row level security;
revoke all on table public.hanz_g2_paper_entry from public, anon, authenticated, service_role;
grant select, insert on table public.hanz_g2_paper_entry to service_role;
