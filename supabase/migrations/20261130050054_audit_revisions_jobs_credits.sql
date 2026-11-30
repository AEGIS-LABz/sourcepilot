-- Reviewed migration content. Parent creates the timestamped migration through CLI.
-- Additive: owner-scoped revisions, resumable events, conservative provider allowance.
alter table public.sourcepilot_projects add column input_revision uuid not null default gen_random_uuid();
alter table public.sourcepilot_projects add column archived boolean not null default false;
grant update(archived, input_revision) on public.sourcepilot_projects to authenticated;

create or replace function public.sourcepilot_touch_project() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  new.updated_at := now();
  if old.requirements_json is distinct from new.requirements_json or old.constraints_json is distinct from new.constraints_json
    or old.offers_json is distinct from new.offers_json or old.matches_json is distinct from new.matches_json
    or old.input_revision is distinct from new.input_revision then
    new.input_revision := gen_random_uuid();
    update public.sourcepilot_action_drafts set invalidated_at = now(), user_approved = false
      where project_id = new.id and invalidated_at is null;
  end if;
  return new;
end; $$;

create or replace function public.sourcepilot_save_optimisation(p_project_id uuid, p_payload jsonb) returns void
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid;
begin
  select input_revision into current_revision from public.sourcepilot_projects
    where id = p_project_id and owner_id = auth.uid() for update;
  if not found then raise insufficient_privilege using message = 'Project ownership required'; end if;
  if p_payload->>'_input_revision' is distinct from current_revision::text then
    raise sqlstate '40001' using message = 'Project inputs changed; old results were not promoted';
  end if;
  insert into public.sourcepilot_optimisation_runs(id, project_id, solver_status, duration_ms, payload_json)
    values ((p_payload->>'optimisation_run_id')::uuid, p_project_id, p_payload->>'solver_status',
      (p_payload->>'duration_ms')::integer, p_payload);
  update public.sourcepilot_projects set status = case when p_payload->>'solver_status' in ('optimal','feasible')
    then 'optimised' else p_payload->>'solver_status' end where id = p_project_id;
end; $$;

create function public.sourcepilot_save_research(p_project_id uuid, p_expected_revision uuid, p_values jsonb) returns void
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid;
begin
  if auth.uid() is null then raise insufficient_privilege using message = 'Authenticated buyer required'; end if;
  select input_revision into current_revision from public.sourcepilot_projects
    where id = p_project_id and owner_id = auth.uid() for update;
  if not found then raise insufficient_privilege using message = 'Project ownership required'; end if;
  if current_revision is distinct from p_expected_revision then
    raise sqlstate '40001' using message = 'Project inputs changed; old research was not promoted';
  end if;
  update public.sourcepilot_projects set offers_json = p_values->'offers_json', matches_json = p_values->'matches_json',
    telemetry_json = coalesce(p_values->'telemetry_json', telemetry_json),
    quotation_json = coalesce(p_values->'quotation_json', quotation_json),
    status = coalesce(p_values->>'status', 'researched'),
    input_revision = case when p_values->>'_invalidate_inputs' = 'true' then gen_random_uuid() else input_revision end
    where id = p_project_id;
end; $$;

create function public.sourcepilot_save_research_and_optimisation(p_project_id uuid, p_expected_revision uuid,
  p_values jsonb, p_payload jsonb) returns void
language plpgsql security invoker set search_path = '' as $$
declare saved_revision uuid;
begin
  perform public.sourcepilot_save_research(p_project_id, p_expected_revision, p_values);
  select input_revision into saved_revision from public.sourcepilot_projects where id = p_project_id;
  perform public.sourcepilot_save_optimisation(p_project_id, p_payload || jsonb_build_object('_input_revision', saved_revision));
end; $$;

-- The optional expected revision prevents one browser tab overwriting newer inputs.
drop function public.sourcepilot_update_requirements(uuid,jsonb,jsonb,jsonb,jsonb,text);
create function public.sourcepilot_update_requirements(p_id uuid, p_requirements jsonb, p_constraints jsonb,
  p_offers jsonb, p_matches jsonb, p_status text, p_expected_revision uuid default null) returns void
language plpgsql security invoker set search_path = '' as $$
declare previous public.sourcepilot_projects;
begin
  select * into previous from public.sourcepilot_projects where id = p_id and owner_id = auth.uid() for update;
  if not found then raise insufficient_privilege using message = 'Project ownership required'; end if;
  if p_expected_revision is not null and previous.input_revision is distinct from p_expected_revision then
    raise sqlstate '40001' using message = 'Project inputs changed';
  end if;
  if previous.requirements_json is distinct from p_requirements or previous.constraints_json is distinct from p_constraints then
    update public.sourcepilot_action_drafts set invalidated_at = now(), user_approved = false
      where project_id = p_id and invalidated_at is null;
  end if;
  update public.sourcepilot_projects set requirements_json = p_requirements, constraints_json = p_constraints,
    offers_json = p_offers, matches_json = p_matches, status = p_status where id = p_id;
end; $$;
revoke execute on function public.sourcepilot_update_requirements(uuid,jsonb,jsonb,jsonb,jsonb,text,uuid) from public, anon;
grant execute on function public.sourcepilot_update_requirements(uuid,jsonb,jsonb,jsonb,jsonb,text,uuid) to authenticated;

create table public.sourcepilot_research_runs (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  owner_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  input_revision uuid not null,
  idempotency_key text check (char_length(idempotency_key) between 1 and 128),
  status text not null default 'running' check (status in ('running','completed','failed','superseded','cancelled','interrupted')),
  last_sequence integer not null default 0 check (last_sequence >= 0),
  error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (project_id, idempotency_key)
);
create index sourcepilot_research_owner_created on public.sourcepilot_research_runs(owner_id, created_at desc);
create index sourcepilot_research_project_created on public.sourcepilot_research_runs(project_id, created_at desc);
create unique index sourcepilot_one_active_research on public.sourcepilot_research_runs(project_id) where status = 'running';
create table public.sourcepilot_research_events (
  run_id uuid not null references public.sourcepilot_research_runs(id) on delete cascade,
  sequence integer not null check (sequence > 0),
  payload_json jsonb not null,
  created_at timestamptz not null default now(),
  primary key (run_id, sequence)
);
alter table public.sourcepilot_research_runs enable row level security;
alter table public.sourcepilot_research_events enable row level security;
revoke all on public.sourcepilot_research_runs, public.sourcepilot_research_events from public, anon, authenticated;
grant select, insert on public.sourcepilot_research_runs, public.sourcepilot_research_events to authenticated;
grant update(status, last_sequence, error, updated_at) on public.sourcepilot_research_runs to authenticated;
create policy research_read on public.sourcepilot_research_runs for select to authenticated
  using (owner_id = (select auth.uid()) and exists (select 1 from public.sourcepilot_projects p where p.id = project_id));
create policy research_create on public.sourcepilot_research_runs for insert to authenticated
  with check (owner_id = (select auth.uid()) and exists (select 1 from public.sourcepilot_projects p where p.id = project_id));
create policy research_edit on public.sourcepilot_research_runs for update to authenticated
  using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));
create policy research_events_read on public.sourcepilot_research_events for select to authenticated
  using (exists (select 1 from public.sourcepilot_research_runs r where r.id = run_id and r.owner_id = (select auth.uid())));
create policy research_events_create on public.sourcepilot_research_events for insert to authenticated
  with check (exists (select 1 from public.sourcepilot_research_runs r where r.id = run_id and r.owner_id = (select auth.uid())));

create function public.sourcepilot_start_research(p_project_id uuid, p_run_id uuid,
  p_expected_revision uuid, p_idempotency_key text default null) returns jsonb
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid; previous public.sourcepilot_research_runs; created public.sourcepilot_research_runs;
begin
  select input_revision into current_revision from public.sourcepilot_projects
    where id = p_project_id and owner_id = auth.uid() for update;
  if not found then raise insufficient_privilege using message = 'Project ownership required'; end if;
  if current_revision is distinct from p_expected_revision then
    raise sqlstate '40001' using message = 'Project inputs changed';
  end if;
  if p_idempotency_key is not null then
    select * into previous from public.sourcepilot_research_runs
      where project_id = p_project_id and idempotency_key = p_idempotency_key;
    if found then return to_jsonb(previous) || jsonb_build_object('_created', false, 'research_run_id', previous.id); end if;
  end if;
  select * into previous from public.sourcepilot_research_runs where project_id = p_project_id and status = 'running' for update;
  if found then
    if previous.input_revision = current_revision and previous.updated_at > now() - interval '10 minutes' then
      return to_jsonb(previous) || jsonb_build_object('_created', false, 'research_run_id', previous.id);
    end if;
    update public.sourcepilot_research_runs set status = case when input_revision = current_revision then 'interrupted' else 'superseded' end,
      error = 'Worker interrupted or project inputs changed. Review usage before retrying.', updated_at = now() where id = previous.id;
  end if;
  insert into public.sourcepilot_research_runs(id, project_id, owner_id, input_revision, idempotency_key)
    values (p_run_id, p_project_id, auth.uid(), current_revision, p_idempotency_key) returning * into created;
  return to_jsonb(created) || jsonb_build_object('_created', true, 'research_run_id', created.id);
end; $$;

create function public.sourcepilot_append_research_event(p_run_id uuid, p_event jsonb) returns jsonb
language plpgsql security invoker set search_path = '' as $$
declare next_sequence integer;
begin
  update public.sourcepilot_research_runs set last_sequence = last_sequence + 1, updated_at = now()
    where id = p_run_id and owner_id = auth.uid() and status = 'running' returning last_sequence into next_sequence;
  if not found then raise sqlstate '40001' using message = 'Research run is unavailable or no longer running'; end if;
  insert into public.sourcepilot_research_events(run_id, sequence, payload_json) values (p_run_id, next_sequence, p_event);
  return p_event || jsonb_build_object('sequence', next_sequence);
end; $$;

create function public.sourcepilot_touch_research() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  new.updated_at := now();
  if old.status <> 'running' and new.status is distinct from old.status then
    raise sqlstate '40001' using message = 'Finished research runs cannot be restarted';
  end if;
  return new;
end; $$;
create trigger sourcepilot_research_updated before update on public.sourcepilot_research_runs
  for each row execute function public.sourcepilot_touch_research();

create table public.sourcepilot_provider_daily_quotas (
  owner_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  day date not null default (now() at time zone 'UTC')::date,
  reserved_credits integer not null default 0 check (reserved_credits >= 0),
  primary key(owner_id, day)
);
create table public.sourcepilot_provider_credit_reservations (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  day date not null default (now() at time zone 'UTC')::date,
  reserved_credits integer not null check (reserved_credits between 1 and 10000),
  actual_known_credits integer check (actual_known_credits >= 0),
  outcome text not null default 'reserved' check (char_length(outcome) between 1 and 32),
  created_at timestamptz not null default now()
);
create index sourcepilot_credit_reservations_owner_day on public.sourcepilot_provider_credit_reservations(owner_id, day);
alter table public.sourcepilot_provider_daily_quotas enable row level security;
alter table public.sourcepilot_provider_credit_reservations enable row level security;
revoke all on public.sourcepilot_provider_daily_quotas, public.sourcepilot_provider_credit_reservations from public, anon, authenticated;
grant select, insert on public.sourcepilot_provider_daily_quotas, public.sourcepilot_provider_credit_reservations to authenticated;
grant update(reserved_credits) on public.sourcepilot_provider_daily_quotas to authenticated;
grant update(actual_known_credits, outcome) on public.sourcepilot_provider_credit_reservations to authenticated;
create policy quotas_read on public.sourcepilot_provider_daily_quotas for select to authenticated using (owner_id = (select auth.uid()));
create policy quotas_create on public.sourcepilot_provider_daily_quotas for insert to authenticated with check (owner_id = (select auth.uid()));
create policy quotas_edit on public.sourcepilot_provider_daily_quotas for update to authenticated
  using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));
create policy reservations_read on public.sourcepilot_provider_credit_reservations for select to authenticated using (owner_id = (select auth.uid()));
create policy reservations_create on public.sourcepilot_provider_credit_reservations for insert to authenticated with check (owner_id = (select auth.uid()));
create policy reservations_edit on public.sourcepilot_provider_credit_reservations for update to authenticated
  using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));

create function public.sourcepilot_monotonic_credit_quota() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  if new.reserved_credits < old.reserved_credits then
    raise insufficient_privilege using message = 'Reserved provider allowance cannot be refunded';
  end if;
  return new;
end; $$;
create trigger sourcepilot_quota_monotonic before update on public.sourcepilot_provider_daily_quotas
  for each row execute function public.sourcepilot_monotonic_credit_quota();

create function public.sourcepilot_reserve_provider_credits(p_credits integer, p_daily_limit integer) returns uuid
language plpgsql security invoker set search_path = '' as $$
declare current_day date := (now() at time zone 'UTC')::date; consumed integer; reservation uuid;
begin
  if auth.uid() is null then raise insufficient_privilege; end if;
  if p_credits < 1 or p_credits > 10000 or p_daily_limit < 1 or p_daily_limit > 100000 or p_credits > p_daily_limit then return null; end if;
  insert into public.sourcepilot_provider_daily_quotas(owner_id, day, reserved_credits)
    values (auth.uid(), current_day, 0) on conflict (owner_id, day) do nothing;
  update public.sourcepilot_provider_daily_quotas set reserved_credits = reserved_credits + p_credits
    where owner_id = auth.uid() and day = current_day and reserved_credits + p_credits <= p_daily_limit
    returning reserved_credits into consumed;
  if not found then return null; end if;
  insert into public.sourcepilot_provider_credit_reservations(owner_id, day, reserved_credits)
    values (auth.uid(), current_day, p_credits) returning id into reservation;
  return reservation;
end; $$;

create function public.sourcepilot_settle_provider_credits(p_reservation uuid, p_actual_known_credits integer, p_outcome text) returns void
language plpgsql security invoker set search_path = '' as $$
begin
  update public.sourcepilot_provider_credit_reservations set actual_known_credits = p_actual_known_credits, outcome = p_outcome
    where id = p_reservation and owner_id = auth.uid() and outcome = 'reserved';
  -- Intentionally no quota refund: even failed/cancelled work may have incurred charges.
end; $$;

revoke execute on function public.sourcepilot_save_research(uuid,uuid,jsonb),
  public.sourcepilot_save_research_and_optimisation(uuid,uuid,jsonb,jsonb),
  public.sourcepilot_start_research(uuid,uuid,uuid,text), public.sourcepilot_append_research_event(uuid,jsonb),
  public.sourcepilot_reserve_provider_credits(integer,integer), public.sourcepilot_settle_provider_credits(uuid,integer,text)
  from public, anon;
grant execute on function public.sourcepilot_save_research(uuid,uuid,jsonb),
  public.sourcepilot_save_research_and_optimisation(uuid,uuid,jsonb,jsonb),
  public.sourcepilot_start_research(uuid,uuid,uuid,text), public.sourcepilot_append_research_event(uuid,jsonb),
  public.sourcepilot_reserve_provider_credits(integer,integer), public.sourcepilot_settle_provider_credits(uuid,integer,text)
  to authenticated;
revoke execute on function public.sourcepilot_touch_research(), public.sourcepilot_monotonic_credit_quota() from public, anon, authenticated;

alter table public.sourcepilot_action_drafts add column plan_id uuid;
alter table public.sourcepilot_action_drafts add column input_revision uuid;
alter table public.sourcepilot_action_drafts add column approved_by uuid;
alter table public.sourcepilot_action_drafts add column approved_at timestamptz;
alter table public.sourcepilot_action_drafts add column revision integer not null default 1 check (revision >= 1);
alter table public.sourcepilot_action_drafts add column approval_request_nonce uuid;
grant update(approval_request_nonce) on public.sourcepilot_action_drafts to authenticated;
create table public.sourcepilot_action_draft_versions (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  draft_id uuid not null,
  payload_json jsonb not null,
  created_at timestamptz not null default now()
);
create index sourcepilot_draft_versions_project_created on public.sourcepilot_action_draft_versions(project_id, created_at desc);
create index sourcepilot_draft_versions_draft_created on public.sourcepilot_action_draft_versions(draft_id, created_at desc);
alter table public.sourcepilot_action_draft_versions enable row level security;
revoke all on public.sourcepilot_action_draft_versions from public, anon, authenticated;
grant select, insert on public.sourcepilot_action_draft_versions to authenticated;
create policy draft_versions_read on public.sourcepilot_action_draft_versions for select to authenticated
  using (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy draft_versions_from_trigger on public.sourcepilot_action_draft_versions for insert to authenticated
  with check (pg_catalog.pg_trigger_depth() > 0 and exists (
    select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));

create function public.sourcepilot_pin_draft_approval() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid;
begin
  select input_revision into current_revision from public.sourcepilot_projects
    where id = new.project_id and owner_id = auth.uid() for update;
  if not found then raise insufficient_privilege using message = 'Project ownership required'; end if;
  if tg_op = 'INSERT' then
    new.input_revision := coalesce(new.input_revision, current_revision);
    new.revision := 1;
    if new.input_revision is distinct from current_revision then
      raise sqlstate '40001' using message = 'Project inputs changed; regenerate the draft';
    end if;
  else
    new.plan_id := old.plan_id; new.input_revision := old.input_revision;
    new.revision := old.revision + case when new.subject is distinct from old.subject or new.body_markdown is distinct from old.body_markdown then 1 else 0 end;
    if (new.subject is distinct from old.subject or new.body_markdown is distinct from old.body_markdown)
      and new.approval_request_nonce is not distinct from old.approval_request_nonce then
      new.user_approved := false;
    end if;
  end if;
  if new.plan_id is not null and not exists (select 1 from public.sourcepilot_optimisation_runs r
    where r.project_id = new.project_id and r.payload_json->'plans' @> jsonb_build_array(jsonb_build_object('id',new.plan_id::text))) then
    raise sqlstate '40001' using message = 'Draft plan is unavailable';
  end if;
  if new.user_approved then
    if new.input_revision is distinct from current_revision or new.invalidated_at is not null then
      raise sqlstate '40001' using message = 'Draft belongs to older inputs; regenerate before approval';
    end if;
    new.approved_by := auth.uid(); new.approved_at := now();
  else new.approved_by := null; new.approved_at := null;
  end if;
  return new;
end; $$;
create trigger sourcepilot_draft_approval before insert or update on public.sourcepilot_action_drafts
  for each row execute function public.sourcepilot_pin_draft_approval();

create function public.sourcepilot_record_draft_version() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  insert into public.sourcepilot_action_draft_versions(project_id,draft_id,payload_json)
    values(new.project_id,new.id,to_jsonb(new));
  return new;
end; $$;
create trigger sourcepilot_draft_version after insert or update on public.sourcepilot_action_drafts
  for each row execute function public.sourcepilot_record_draft_version();
revoke execute on function public.sourcepilot_pin_draft_approval(), public.sourcepilot_record_draft_version() from public, anon, authenticated;
