-- SourcePilot uses user JWTs, not a service-role key, for all application data.
create table public.sourcepilot_projects (
  id uuid primary key,
  owner_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  title text not null check (char_length(title) between 1 and 300),
  source_type text not null,
  status text not null default 'draft',
  requirements_json jsonb not null default '[]',
  constraints_json jsonb not null default '{}',
  clarifications_json jsonb not null default '[]',
  offers_json jsonb not null default '{}',
  matches_json jsonb not null default '{}',
  quotation_json jsonb,
  telemetry_json jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index sourcepilot_projects_owner_updated on public.sourcepilot_projects(owner_id, updated_at desc);

create table public.sourcepilot_optimisation_runs (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  solver_status text not null,
  duration_ms integer not null check (duration_ms >= 0),
  payload_json jsonb not null,
  created_at timestamptz not null default now()
);
create index sourcepilot_runs_project_created on public.sourcepilot_optimisation_runs(project_id, created_at desc);

create table public.sourcepilot_rescue_scenarios (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  payload_json jsonb not null,
  created_at timestamptz not null default now()
);
create index sourcepilot_rescues_project_created on public.sourcepilot_rescue_scenarios(project_id, created_at desc);

create table public.sourcepilot_action_drafts (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  draft_type text not null,
  supplier_domain text,
  subject text not null check (char_length(subject) between 1 and 400),
  body_markdown text not null check (char_length(body_markdown) between 1 and 50000),
  cited_urls jsonb not null default '[]',
  user_approved boolean not null default false,
  invalidated_at timestamptz,
  created_at timestamptz not null default now()
);
create index sourcepilot_drafts_project_created on public.sourcepilot_action_drafts(project_id, created_at desc);

create table public.sourcepilot_activity (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users(id) on delete cascade,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  event_type text not null,
  metadata jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index sourcepilot_activity_owner_created on public.sourcepilot_activity(owner_id, created_at desc);
create index sourcepilot_activity_project_created on public.sourcepilot_activity(project_id, created_at desc);

alter table public.sourcepilot_projects enable row level security;
alter table public.sourcepilot_optimisation_runs enable row level security;
alter table public.sourcepilot_rescue_scenarios enable row level security;
alter table public.sourcepilot_action_drafts enable row level security;
alter table public.sourcepilot_activity enable row level security;

revoke all on public.sourcepilot_projects, public.sourcepilot_optimisation_runs,
  public.sourcepilot_rescue_scenarios, public.sourcepilot_action_drafts, public.sourcepilot_activity from anon, authenticated;
grant select, insert on public.sourcepilot_projects to authenticated;
grant update(title, source_type, status, requirements_json, constraints_json, clarifications_json,
  offers_json, matches_json, quotation_json, telemetry_json) on public.sourcepilot_projects to authenticated;
grant select, insert on public.sourcepilot_optimisation_runs, public.sourcepilot_rescue_scenarios to authenticated;
grant select, insert on public.sourcepilot_action_drafts to authenticated;
grant update(subject, body_markdown, user_approved, invalidated_at) on public.sourcepilot_action_drafts to authenticated;
grant select, insert on public.sourcepilot_activity to authenticated;

create policy projects_read on public.sourcepilot_projects for select to authenticated
  using (owner_id = (select auth.uid()));
create policy projects_create on public.sourcepilot_projects for insert to authenticated
  with check (owner_id = (select auth.uid()));
create policy projects_edit on public.sourcepilot_projects for update to authenticated
  using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));

create policy runs_read on public.sourcepilot_optimisation_runs for select to authenticated
  using (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy runs_create on public.sourcepilot_optimisation_runs for insert to authenticated
  with check (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy rescues_read on public.sourcepilot_rescue_scenarios for select to authenticated
  using (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy rescues_create on public.sourcepilot_rescue_scenarios for insert to authenticated
  with check (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy drafts_read on public.sourcepilot_action_drafts for select to authenticated
  using (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy drafts_create on public.sourcepilot_action_drafts for insert to authenticated
  with check (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy drafts_edit on public.sourcepilot_action_drafts for update to authenticated
  using (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())))
  with check (exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));
create policy activity_read on public.sourcepilot_activity for select to authenticated
  using (owner_id = (select auth.uid()));
-- Activity can only be appended by database triggers, not forged through the REST API.
create policy activity_from_trigger on public.sourcepilot_activity for insert to authenticated
  with check (owner_id = (select auth.uid()) and pg_catalog.pg_trigger_depth() > 0
    and exists (select 1 from public.sourcepilot_projects p where p.id = project_id and p.owner_id = (select auth.uid())));

create function public.sourcepilot_touch_project() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin new.updated_at := now(); return new; end;
$$;
create trigger sourcepilot_project_updated before update on public.sourcepilot_projects
  for each row execute function public.sourcepilot_touch_project();

create function public.sourcepilot_record_activity() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare target_project uuid; buyer uuid; event_name text; details jsonb := '{}';
begin
  if tg_table_name = 'sourcepilot_projects' then
    target_project := new.id; buyer := new.owner_id;
    if tg_op = 'INSERT' then event_name := 'project.created'; details := jsonb_build_object('source_type', new.source_type);
    elsif old.requirements_json is distinct from new.requirements_json or old.constraints_json is distinct from new.constraints_json
      then event_name := 'requirements.updated';
    elsif old.offers_json is distinct from new.offers_json or old.matches_json is distinct from new.matches_json
      then event_name := 'research.updated';
    elsif old.status is distinct from new.status then event_name := 'project.status_changed'; details := jsonb_build_object('status', new.status);
    else return new; end if;
  else
    target_project := new.project_id;
    select p.owner_id into buyer from public.sourcepilot_projects p where p.id = target_project;
    if buyer is distinct from auth.uid() then raise insufficient_privilege using message = 'Project ownership required'; end if;
    if tg_table_name = 'sourcepilot_optimisation_runs' then
      event_name := 'optimisation.completed'; details := jsonb_build_object('run_id', new.id, 'solver_status', new.solver_status);
    elsif tg_table_name = 'sourcepilot_rescue_scenarios' then event_name := 'rescue.simulated'; details := jsonb_build_object('scenario_id', new.id);
    elsif tg_op = 'INSERT' then event_name := 'draft.created'; details := jsonb_build_object('draft_id', new.id, 'type', new.draft_type);
    elsif new.invalidated_at is not null and old.invalidated_at is null then event_name := 'draft.invalidated';
    elsif new.user_approved then event_name := 'draft.approved';
    else event_name := 'draft.updated'; end if;
  end if;
  insert into public.sourcepilot_activity(owner_id, project_id, event_type, metadata)
    values (buyer, target_project, event_name, details);
  return new;
end;
$$;
create trigger sourcepilot_project_activity after insert or update on public.sourcepilot_projects
  for each row execute function public.sourcepilot_record_activity();
create trigger sourcepilot_run_activity after insert on public.sourcepilot_optimisation_runs
  for each row execute function public.sourcepilot_record_activity();
create trigger sourcepilot_rescue_activity after insert on public.sourcepilot_rescue_scenarios
  for each row execute function public.sourcepilot_record_activity();
create trigger sourcepilot_draft_activity after insert or update on public.sourcepilot_action_drafts
  for each row execute function public.sourcepilot_record_activity();
revoke execute on function public.sourcepilot_record_activity(), public.sourcepilot_touch_project() from public, anon, authenticated;

-- Both RPCs run as the authenticated caller and retain all row-level policies.
create function public.sourcepilot_update_requirements(p_id uuid, p_requirements jsonb, p_constraints jsonb,
  p_offers jsonb, p_matches jsonb, p_status text) returns void
language plpgsql security invoker set search_path = '' as $$
declare previous public.sourcepilot_projects;
begin
  select * into previous from public.sourcepilot_projects where id = p_id and owner_id = auth.uid() for update;
  if not found then raise insufficient_privilege using message = 'Project ownership required'; end if;
  if previous.requirements_json is distinct from p_requirements or previous.constraints_json is distinct from p_constraints then
    update public.sourcepilot_action_drafts set invalidated_at = now(), user_approved = false
      where project_id = p_id and invalidated_at is null;
  end if;
  update public.sourcepilot_projects set requirements_json = p_requirements, constraints_json = p_constraints,
    offers_json = p_offers, matches_json = p_matches, status = p_status where id = p_id;
end;
$$;
create function public.sourcepilot_save_optimisation(p_project_id uuid, p_payload jsonb) returns void
language plpgsql security invoker set search_path = '' as $$
begin
  perform 1 from public.sourcepilot_projects where id = p_project_id and owner_id = auth.uid() for update;
  if not found then raise insufficient_privilege using message = 'Project ownership required'; end if;
  insert into public.sourcepilot_optimisation_runs(id, project_id, solver_status, duration_ms, payload_json)
    values ((p_payload->>'optimisation_run_id')::uuid, p_project_id, p_payload->>'solver_status', (p_payload->>'duration_ms')::integer, p_payload);
  update public.sourcepilot_projects set status = case when p_payload->>'solver_status' in ('optimal','feasible') then 'optimised' else p_payload->>'solver_status' end
    where id = p_project_id;
end;
$$;
revoke execute on function public.sourcepilot_update_requirements(uuid,jsonb,jsonb,jsonb,jsonb,text),
  public.sourcepilot_save_optimisation(uuid,jsonb) from public, anon;
grant execute on function public.sourcepilot_update_requirements(uuid,jsonb,jsonb,jsonb,jsonb,text),
  public.sourcepilot_save_optimisation(uuid,jsonb) to authenticated;
