-- Apply after the project-role/collaboration migration. All functions remain invoker-scoped.
create table public.sourcepilot_source_observations (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  owner_id uuid not null references auth.users(id) on delete cascade,
  recorded_by uuid not null default auth.uid() references auth.users(id),
  requirement_id text not null,
  supplier_domain text not null,
  offer_url text not null,
  payload_json jsonb not null,
  observed_at timestamptz not null,
  created_at timestamptz not null default now()
);
create index sourcepilot_observation_project_time on public.sourcepilot_source_observations(project_id, observed_at desc);
create index sourcepilot_observation_source_time on public.sourcepilot_source_observations(project_id, requirement_id, supplier_domain, observed_at desc);
create table public.sourcepilot_source_watches (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  owner_id uuid not null references auth.users(id) on delete cascade,
  buyer_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  payload_json jsonb not null check (
    jsonb_typeof(payload_json->'requirement_id')='string'
    and char_length(payload_json->>'requirement_id') between 1 and 64
    and jsonb_typeof(payload_json->'notify_in_stock')='boolean'
    and payload_json->>'credit_cap'='0'
    and jsonb_typeof(payload_json->'unit_price_below_paise') in ('number','null')
    and (jsonb_typeof(payload_json->'unit_price_below_paise')='null'
      or ((payload_json->>'unit_price_below_paise')::numeric between 0 and 1000000000000
        and (payload_json->>'unit_price_below_paise')::numeric % 1 = 0))
    and (payload_json->>'notify_in_stock'='true' or jsonb_typeof(payload_json->'unit_price_below_paise')='number')
  ),
  enabled boolean not null default true,
  created_at timestamptz not null default now()
);
create index sourcepilot_watch_project_buyer on public.sourcepilot_source_watches(project_id, buyer_id);
create table public.sourcepilot_source_notifications (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  owner_id uuid not null references auth.users(id) on delete cascade,
  buyer_id uuid not null references auth.users(id) on delete cascade,
  watch_id uuid not null references public.sourcepilot_source_watches(id) on delete cascade,
  observation_id uuid not null references public.sourcepilot_source_observations(id) on delete cascade,
  payload_json jsonb not null,
  created_at timestamptz not null default now()
);
create index sourcepilot_notifications_buyer_project on public.sourcepilot_source_notifications(buyer_id, project_id, created_at desc);
create index sourcepilot_notifications_watch on public.sourcepilot_source_notifications(watch_id);
create index sourcepilot_notifications_observation on public.sourcepilot_source_notifications(observation_id);
create index sourcepilot_observation_owner on public.sourcepilot_source_observations(owner_id);
create index sourcepilot_observation_recorder on public.sourcepilot_source_observations(recorded_by);
create index sourcepilot_watch_owner on public.sourcepilot_source_watches(owner_id);
create index sourcepilot_watch_buyer on public.sourcepilot_source_watches(buyer_id);
create index sourcepilot_notifications_owner on public.sourcepilot_source_notifications(owner_id);

alter table public.sourcepilot_source_observations enable row level security;
alter table public.sourcepilot_source_watches enable row level security;
alter table public.sourcepilot_source_notifications enable row level security;
revoke all on public.sourcepilot_source_observations, public.sourcepilot_source_watches, public.sourcepilot_source_notifications from public, anon, authenticated;
grant select, insert on public.sourcepilot_source_observations to authenticated;
grant select, insert, delete on public.sourcepilot_source_watches to authenticated;
grant update(enabled) on public.sourcepilot_source_watches to authenticated;
grant select, insert on public.sourcepilot_source_notifications to authenticated;

create policy observations_read on public.sourcepilot_source_observations for select to authenticated
using (public.sourcepilot_project_role(project_id) is not null
  and exists (select 1 from public.sourcepilot_projects p where p.id=project_id and p.owner_id=sourcepilot_source_observations.owner_id));
create policy observations_insert on public.sourcepilot_source_observations for insert to authenticated
with check (recorded_by=(select auth.uid()) and public.sourcepilot_project_role(project_id) in ('owner','buyer')
  and exists (select 1 from public.sourcepilot_projects p where p.id=project_id and p.owner_id=sourcepilot_source_observations.owner_id));
-- Observations have no update/delete grant or policy: source history is append-only.

create policy watches_read on public.sourcepilot_source_watches for select to authenticated
using ((buyer_id=(select auth.uid()) or public.sourcepilot_project_role(project_id) in ('owner','buyer'))
  and exists (select 1 from public.sourcepilot_projects p where p.id=project_id and p.owner_id=sourcepilot_source_watches.owner_id));
create policy watches_insert on public.sourcepilot_source_watches for insert to authenticated
with check (buyer_id=(select auth.uid()) and public.sourcepilot_project_role(project_id) is not null
  and payload_json->>'credit_cap'='0'
  and exists (select 1 from public.sourcepilot_projects p where p.id=project_id and p.owner_id=sourcepilot_source_watches.owner_id));
create policy watches_update on public.sourcepilot_source_watches for update to authenticated
using (buyer_id=(select auth.uid()) and public.sourcepilot_project_role(project_id) is not null)
with check (buyer_id=(select auth.uid()) and public.sourcepilot_project_role(project_id) is not null
  and payload_json->>'credit_cap'='0'
  and exists (select 1 from public.sourcepilot_projects p where p.id=project_id and p.owner_id=sourcepilot_source_watches.owner_id));
create policy watches_delete on public.sourcepilot_source_watches for delete to authenticated
using (buyer_id=(select auth.uid()) and public.sourcepilot_project_role(project_id) is not null);

create policy notifications_read on public.sourcepilot_source_notifications for select to authenticated
using (buyer_id=(select auth.uid()) and public.sourcepilot_project_role(project_id) is not null);
create policy notifications_insert on public.sourcepilot_source_notifications for insert to authenticated
with check (public.sourcepilot_project_role(project_id) in ('owner','buyer')
  and exists (select 1 from public.sourcepilot_source_watches w where w.id=watch_id
    and w.project_id=sourcepilot_source_notifications.project_id and w.owner_id=sourcepilot_source_notifications.owner_id
    and w.buyer_id=sourcepilot_source_notifications.buyer_id and w.enabled)
  and exists (select 1 from public.sourcepilot_source_observations o where o.id=observation_id
    and o.project_id=sourcepilot_source_notifications.project_id and o.owner_id=sourcepilot_source_notifications.owner_id));

-- One transaction keeps source history and its generated notifications together.
-- Replaying a completed bundle repairs a missing notification without duplicating it.
create function public.sourcepilot_record_source_observation(p_observation jsonb, p_notifications jsonb default '[]')
returns boolean language plpgsql security invoker set search_path='' as $$
declare added integer; alert jsonb;
begin
  if public.sourcepilot_project_role((p_observation->>'project_id')::uuid) not in ('owner','buyer')
    or public.sourcepilot_project_role((p_observation->>'project_id')::uuid) is null
    or (p_observation->>'recorded_by')::uuid is distinct from auth.uid() then
    raise exception 'Project write access required' using errcode='42501';
  end if;
  insert into public.sourcepilot_source_observations(id,project_id,owner_id,recorded_by,requirement_id,supplier_domain,offer_url,payload_json,observed_at,created_at)
  values ((p_observation->>'id')::uuid,(p_observation->>'project_id')::uuid,(p_observation->>'owner_id')::uuid,
    (p_observation->>'recorded_by')::uuid,p_observation->>'requirement_id',p_observation->>'supplier_domain',
    p_observation->>'offer_url',p_observation->'payload_json',(p_observation->>'observed_at')::timestamptz,
    (p_observation->>'created_at')::timestamptz) on conflict(id) do nothing;
  get diagnostics added=row_count;
  if jsonb_array_length(p_notifications)>1000 then raise exception 'Too many observation alerts'; end if;
  for alert in select value from jsonb_array_elements(p_notifications) loop
    if alert->>'observation_id' is distinct from p_observation->>'id'
      or alert->>'project_id' is distinct from p_observation->>'project_id' then
      raise exception 'Observation and alert projects must match' using errcode='42501';
    end if;
    insert into public.sourcepilot_source_notifications(id,project_id,owner_id,buyer_id,watch_id,observation_id,payload_json,created_at)
    values ((alert->>'id')::uuid,(alert->>'project_id')::uuid,(alert->>'owner_id')::uuid,(alert->>'buyer_id')::uuid,
      (alert->>'watch_id')::uuid,(alert->>'observation_id')::uuid,alert->'payload_json',(alert->>'created_at')::timestamptz)
    on conflict(id) do nothing;
  end loop;
  return added>0;
end;
$$;
revoke all on function public.sourcepilot_record_source_observation(jsonb,jsonb) from public;
grant execute on function public.sourcepilot_record_source_observation(jsonb,jsonb) to authenticated;
