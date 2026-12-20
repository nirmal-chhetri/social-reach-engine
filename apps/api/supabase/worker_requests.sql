-- Run as the project database owner. The API connects as postgres.
create extension if not exists pg_cron;
create extension if not exists pg_net with schema extensions;

create schema if not exists sre_ops;
revoke all on schema sre_ops from public, anon, authenticated;

create table if not exists sre_ops.worker_requests (
    request_id bigint primary key,
    path text not null,
    ticket_digest bytea unique not null,
    issued_at timestamptz not null default clock_timestamp(),
    consumed_at timestamptz
);
alter table sre_ops.worker_requests enable row level security;
revoke all on sre_ops.worker_requests from public, anon, authenticated;

create or replace function sre_ops.enqueue(job text, api_base text)
returns bigint language plpgsql set search_path = '' as $$
declare
    ticket text := gen_random_uuid()::text;
    endpoint text := '/v1/internal/cron/' || job;
    request_id bigint;
begin
    if job not in ('refresh-tokens', 'dispatch-scheduled', 'sync-metrics', 'cleanup-media')
       or api_base !~ '^https://[a-z0-9.-]+$' then
        raise exception 'Invalid worker configuration';
    end if;
    delete from sre_ops.worker_requests where issued_at < now() - interval '7 days';
    select net.http_post(
        url := api_base || endpoint,
        headers := jsonb_build_object('Content-Type', 'application/json', 'X-Worker-Ticket', ticket),
        body := '{}'::jsonb, timeout_milliseconds := 110000
    ) into request_id;
    insert into sre_ops.worker_requests (request_id, path, ticket_digest)
    values (request_id, endpoint, sha256(convert_to(ticket, 'UTF8')));
    return request_id;
end;
$$;
revoke execute on function sre_ops.enqueue(text,text) from public, anon, authenticated;

-- Only the owner can inspect request outcomes. Never select the queue headers.
create or replace view sre_ops.worker_status as
select w.request_id, w.path, w.issued_at, w.consumed_at, r.status_code,
       case when r.status_code = 200 then r.content::jsonb end as counts,
       r.timed_out
from sre_ops.worker_requests w
left join net._http_response r on r.id = w.request_id;
revoke all on sre_ops.worker_status from public, anon, authenticated;
