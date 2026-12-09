create table public.hanz_g2_point_in_time_archive (
    capture_id text primary key check (capture_id ~ '^[0-9]+:[0-9]+$'),
    captured_at timestamptz not null,
    recorded_at timestamptz not null default clock_timestamp(),
    commit_sha text not null check (commit_sha ~ '^[0-9a-f]{40}$'),
    source_latest_at timestamptz not null check (source_latest_at <= captured_at),
    rows_read integer not null check (rows_read between 1 and 500),
    ranks jsonb not null check (jsonb_array_length(ranks) between 1 and rows_read),
    selected jsonb not null check (jsonb_array_length(selected) <= 5),
    check (captured_at <= recorded_at)
);

alter table public.hanz_g2_point_in_time_archive enable row level security;
revoke all on table public.hanz_g2_point_in_time_archive from public, anon, authenticated, service_role;
grant select, insert on table public.hanz_g2_point_in_time_archive to service_role;

create index hanz_g2_point_in_time_captured_at_idx
    on public.hanz_g2_point_in_time_archive (captured_at);
