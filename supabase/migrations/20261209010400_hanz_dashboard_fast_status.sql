create table public.hanz_dashboard_fast_status (
    id text primary key check (id = 'bei-fast'),
    data_status text not null check (data_status in ('FRESH', 'STALE', 'PARTIAL', 'UNVERIFIED')),
    last_scan_at timestamptz,
    last_market_bar_at timestamptz,
    symbols_monitored integer check (symbols_monitored >= 0),
    published_at timestamptz not null
);

alter table public.hanz_dashboard_fast_status enable row level security;
revoke all on table public.hanz_dashboard_fast_status from public, anon, authenticated, service_role;
grant select on table public.hanz_dashboard_fast_status to anon, authenticated;
grant select, insert, update on table public.hanz_dashboard_fast_status to service_role;
create policy read_fast_dashboard_status on public.hanz_dashboard_fast_status
    for select to anon, authenticated using (id = 'bei-fast');
