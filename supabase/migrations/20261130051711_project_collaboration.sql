-- Apply after revision_jobs_migration. Shared access is membership scoped; ownership stays immutable.
create schema if not exists private;
revoke all on schema private from public, anon;
grant usage on schema private to authenticated;

-- Only the caller's confirmed Auth email is exposed; user_metadata never authorizes invitations.
create function private.sourcepilot_verified_email() returns text
language sql stable security definer set search_path = '' as $$
  select lower(u.email) from auth.users u where u.id = auth.uid()
    and u.email_confirmed_at is not null and not coalesce(u.is_anonymous,false);
$$;
revoke execute on function private.sourcepilot_verified_email() from public, anon;
grant execute on function private.sourcepilot_verified_email() to authenticated;

create table public.sourcepilot_project_memberships (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  owner_id uuid not null references auth.users(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null check(role in ('buyer','reviewer','approver')),
  created_at timestamptz not null default now(),
  unique(project_id,user_id)
);
create index sourcepilot_memberships_user_project on public.sourcepilot_project_memberships(user_id,project_id);
create index sourcepilot_memberships_owner_project on public.sourcepilot_project_memberships(owner_id,project_id);
create table public.sourcepilot_project_invites (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  owner_id uuid not null references auth.users(id) on delete cascade,
  recipient_email text not null check(char_length(recipient_email) between 3 and 320 and recipient_email=lower(recipient_email)),
  role text not null check(role in ('buyer','reviewer','approver')),
  token_hash text not null unique check(char_length(token_hash)=64),
  expires_at timestamptz not null,
  accepted_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);
create index sourcepilot_invites_project_created on public.sourcepilot_project_invites(project_id,created_at desc);
create index sourcepilot_invites_owner on public.sourcepilot_project_invites(owner_id);
create index sourcepilot_invites_recipient on public.sourcepilot_project_invites(recipient_email);
create table public.sourcepilot_project_comments (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  author_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  body text not null check(char_length(btrim(body)) between 1 and 5000),
  created_at timestamptz not null default now()
);
create index sourcepilot_comments_project_created on public.sourcepilot_project_comments(project_id,created_at desc);
create index sourcepilot_comments_author on public.sourcepilot_project_comments(author_id);
alter table public.sourcepilot_project_memberships enable row level security;
alter table public.sourcepilot_project_invites enable row level security;
alter table public.sourcepilot_project_comments enable row level security;
revoke all on public.sourcepilot_project_memberships,public.sourcepilot_project_invites,public.sourcepilot_project_comments from public,anon,authenticated;
grant select,insert,delete on public.sourcepilot_project_memberships to authenticated;
grant update(role) on public.sourcepilot_project_memberships to authenticated;
grant select,insert on public.sourcepilot_project_invites,public.sourcepilot_project_comments to authenticated;
grant update(accepted_at,revoked_at) on public.sourcepilot_project_invites to authenticated;

-- Self/owner visibility has no project-table subquery, preventing recursive project RLS.
create policy memberships_read on public.sourcepilot_project_memberships for select to authenticated
  using(user_id=(select auth.uid()) or owner_id=(select auth.uid()));
create policy invitations_read on public.sourcepilot_project_invites for select to authenticated
  using(owner_id=(select auth.uid()) or recipient_email=(select private.sourcepilot_verified_email()));

drop policy projects_read on public.sourcepilot_projects;
create policy projects_read on public.sourcepilot_projects for select to authenticated
  using(owner_id=(select auth.uid()) or exists(select 1 from public.sourcepilot_project_memberships m
    where m.project_id=sourcepilot_projects.id and m.user_id=(select auth.uid()) and m.owner_id=sourcepilot_projects.owner_id));

create function public.sourcepilot_project_role(p_project_id uuid) returns text
language sql stable security invoker set search_path = '' as $$
  select case when p.owner_id=auth.uid() then 'owner' else
    (select m.role from public.sourcepilot_project_memberships m where m.project_id=p.id and m.user_id=auth.uid()
      and m.owner_id=p.owner_id) end
  from public.sourcepilot_projects p where p.id=p_project_id;
$$;
revoke execute on function public.sourcepilot_project_role(uuid) from public,anon;
grant execute on function public.sourcepilot_project_role(uuid) to authenticated;

create policy memberships_create on public.sourcepilot_project_memberships for insert to authenticated with check(
  (owner_id=(select auth.uid()) and exists(select 1 from public.sourcepilot_projects p where p.id=sourcepilot_project_memberships.project_id and p.owner_id=sourcepilot_project_memberships.owner_id))
  or (user_id=(select auth.uid()) and exists(
    select 1 from public.sourcepilot_project_invites i where i.project_id=sourcepilot_project_memberships.project_id and i.owner_id=sourcepilot_project_memberships.owner_id
      and i.recipient_email=(select private.sourcepilot_verified_email()) and i.role=sourcepilot_project_memberships.role
      and i.accepted_at is null and i.revoked_at is null and i.expires_at>now())));
create policy memberships_edit on public.sourcepilot_project_memberships for update to authenticated
  using(owner_id=(select auth.uid()) or user_id=(select auth.uid())) with check(
    owner_id=(select auth.uid()) or (user_id=(select auth.uid()) and exists(
      select 1 from public.sourcepilot_project_invites i where i.project_id=sourcepilot_project_memberships.project_id and i.owner_id=sourcepilot_project_memberships.owner_id
        and i.recipient_email=(select private.sourcepilot_verified_email()) and i.role=sourcepilot_project_memberships.role
        and i.accepted_at is null and i.revoked_at is null and i.expires_at>now())));
create policy memberships_delete on public.sourcepilot_project_memberships for delete to authenticated using(owner_id=(select auth.uid()));
create policy invitations_create on public.sourcepilot_project_invites for insert to authenticated with check(
  owner_id=(select auth.uid()) and public.sourcepilot_project_role(project_id)='owner');
create policy invitations_edit on public.sourcepilot_project_invites for update to authenticated
  using(owner_id=(select auth.uid()) or recipient_email=(select private.sourcepilot_verified_email()))
  with check(owner_id=(select auth.uid()) or recipient_email=(select private.sourcepilot_verified_email()));
create policy comments_read on public.sourcepilot_project_comments for select to authenticated using(public.sourcepilot_project_role(project_id) is not null);
create policy comments_create on public.sourcepilot_project_comments for insert to authenticated
  with check(author_id=(select auth.uid()) and public.sourcepilot_project_role(project_id) is not null);

-- Invite receipt is atomic and never relies on editable metadata or a URL email parameter.
create function public.sourcepilot_accept_project_invite(p_token_hash text) returns jsonb
language plpgsql security invoker set search_path = '' as $$
declare invitation public.sourcepilot_project_invites; verified_email text;
begin
  verified_email := private.sourcepilot_verified_email();
  if verified_email is null then raise insufficient_privilege using message='Confirmed invited email required'; end if;
  select * into invitation from public.sourcepilot_project_invites where token_hash=p_token_hash
    and recipient_email=verified_email and accepted_at is null and revoked_at is null and expires_at>now() for update;
  if not found then return null; end if;
  if invitation.owner_id=auth.uid() then return null; end if;
  insert into public.sourcepilot_project_memberships(project_id,owner_id,user_id,role)
    values(invitation.project_id,invitation.owner_id,auth.uid(),invitation.role)
    on conflict(project_id,user_id) do update set role=excluded.role;
  update public.sourcepilot_project_invites set accepted_at=now() where id=invitation.id;
  return jsonb_build_object('project_id',invitation.project_id,'role',invitation.role);
end; $$;
revoke execute on function public.sourcepilot_accept_project_invite(text) from public,anon;
grant execute on function public.sourcepilot_accept_project_invite(text) to authenticated;

create function public.sourcepilot_invite_terminal_guard() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  if (old.accepted_at is not null and new.accepted_at is distinct from old.accepted_at)
    or (old.revoked_at is not null and new.revoked_at is distinct from old.revoked_at) then
    raise insufficient_privilege using message='Used or revoked invitations cannot be reactivated';
  end if;
  return new;
end; $$;
create trigger sourcepilot_invite_terminal_before_update before update on public.sourcepilot_project_invites
  for each row execute function public.sourcepilot_invite_terminal_guard();
revoke execute on function public.sourcepilot_invite_terminal_guard() from public,anon,authenticated;

drop policy projects_edit on public.sourcepilot_projects;
create policy projects_edit on public.sourcepilot_projects for update to authenticated
  using(owner_id=(select auth.uid()) or exists(select 1 from public.sourcepilot_project_memberships m
    where m.project_id=sourcepilot_projects.id and m.user_id=(select auth.uid()) and m.owner_id=sourcepilot_projects.owner_id and m.role='buyer'))
  with check(owner_id=(select auth.uid()) or exists(select 1 from public.sourcepilot_project_memberships m
    where m.project_id=sourcepilot_projects.id and m.user_id=(select auth.uid()) and m.owner_id=sourcepilot_projects.owner_id and m.role='buyer'));

-- Child permissions are independently constrained at the database boundary.
drop policy runs_read on public.sourcepilot_optimisation_runs;
drop policy runs_create on public.sourcepilot_optimisation_runs;
create policy runs_read on public.sourcepilot_optimisation_runs for select to authenticated using(public.sourcepilot_project_role(project_id) is not null);
create policy runs_create on public.sourcepilot_optimisation_runs for insert to authenticated with check(public.sourcepilot_project_role(project_id) in('owner','buyer'));
drop policy rescues_read on public.sourcepilot_rescue_scenarios;
drop policy rescues_create on public.sourcepilot_rescue_scenarios;
create policy rescues_read on public.sourcepilot_rescue_scenarios for select to authenticated using(public.sourcepilot_project_role(project_id) is not null);
create policy rescues_create on public.sourcepilot_rescue_scenarios for insert to authenticated with check(public.sourcepilot_project_role(project_id) in('owner','buyer'));
drop policy drafts_read on public.sourcepilot_action_drafts;
drop policy drafts_create on public.sourcepilot_action_drafts;
drop policy drafts_edit on public.sourcepilot_action_drafts;
create policy drafts_read on public.sourcepilot_action_drafts for select to authenticated using(public.sourcepilot_project_role(project_id) is not null);
create policy drafts_create on public.sourcepilot_action_drafts for insert to authenticated with check(public.sourcepilot_project_role(project_id) in('owner','buyer'));
create policy drafts_edit on public.sourcepilot_action_drafts for update to authenticated
  using(public.sourcepilot_project_role(project_id) in('owner','buyer','approver'))
  with check(public.sourcepilot_project_role(project_id) in('owner','buyer','approver'));

-- Reuse existing revision/normalisation logic while enforcing role-specific mutation intent.
create function public.sourcepilot_team_project_guard() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
  if coalesce(public.sourcepilot_project_role(old.id),'') not in('owner','buyer') then raise insufficient_privilege; end if;
  if old.owner_id is distinct from new.owner_id then raise insufficient_privilege using message='Project ownership is immutable'; end if;
  return new;
end; $$;
create trigger sourcepilot_team_project_before_update before update on public.sourcepilot_projects
  for each row execute function public.sourcepilot_team_project_guard();

create function public.sourcepilot_team_draft_guard() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare actor_role text;
begin
  actor_role := public.sourcepilot_project_role(new.project_id);
  if tg_op='INSERT' then
    if coalesce(actor_role,'') not in('owner','buyer') then raise insufficient_privilege; end if;
  elsif (new.subject is distinct from old.subject or new.body_markdown is distinct from old.body_markdown)
    and coalesce(actor_role,'') not in('owner','buyer') then
    raise insufficient_privilege using message='Approvers cannot edit action content';
  end if;
  if tg_op='UPDATE' and new.invalidated_at is distinct from old.invalidated_at
    and coalesce(actor_role,'') not in('owner','buyer') then
    raise insufficient_privilege using message='Approvers cannot invalidate action drafts';
  end if;
  if new.user_approved and coalesce(actor_role,'') not in('owner','approver') then
    raise insufficient_privilege using message='An owner or approver must sign off';
  end if;
  return new;
end; $$;
create trigger sourcepilot_team_draft_before_update before insert or update on public.sourcepilot_action_drafts
  for each row execute function public.sourcepilot_team_draft_guard();
revoke execute on function public.sourcepilot_team_project_guard(),public.sourcepilot_team_draft_guard() from public,anon,authenticated;

create function public.sourcepilot_record_team_activity() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare target uuid; buyer uuid; details jsonb; event_name text;
begin
  if tg_op='DELETE' then target:=old.project_id; else target:=new.project_id; end if;
  select owner_id into buyer from public.sourcepilot_projects where id=target;
  if tg_table_name='sourcepilot_project_comments' then
    event_name:='team.comment_posted'; details:=jsonb_build_object('comment_id',new.id,'actor_id',auth.uid());
  elsif tg_table_name='sourcepilot_project_invites' then
    event_name:='team.invitation_'||case when tg_op='INSERT' then 'created' when new.revoked_at is not null then 'revoked' else 'accepted' end;
    details:=jsonb_build_object('invite_id',new.id,'actor_id',auth.uid());
  elsif tg_op='DELETE' then
    event_name:='team.member_removed'; details:=jsonb_build_object('user_id',old.user_id,'actor_id',auth.uid());
  else
    event_name:='team.member_added'; details:=jsonb_build_object('user_id',new.user_id,'role',new.role,'actor_id',auth.uid());
  end if;
  insert into public.sourcepilot_activity(owner_id,project_id,event_type,metadata) values(buyer,target,event_name,details);
  if tg_op='DELETE' then return old; else return new; end if;
end; $$;
create trigger sourcepilot_membership_activity after insert or update or delete on public.sourcepilot_project_memberships
  for each row execute function public.sourcepilot_record_team_activity();
create trigger sourcepilot_invitation_activity after insert or update on public.sourcepilot_project_invites
  for each row execute function public.sourcepilot_record_team_activity();
create trigger sourcepilot_comment_activity after insert on public.sourcepilot_project_comments
  for each row execute function public.sourcepilot_record_team_activity();
revoke execute on function public.sourcepilot_record_team_activity() from public,anon,authenticated;

drop policy activity_read on public.sourcepilot_activity;
drop policy activity_from_trigger on public.sourcepilot_activity;
create policy activity_read on public.sourcepilot_activity for select to authenticated using(public.sourcepilot_project_role(project_id) is not null);
create policy activity_from_trigger on public.sourcepilot_activity for insert to authenticated with check(
  pg_catalog.pg_trigger_depth()>0 and public.sourcepilot_project_role(project_id) is not null
  and exists(select 1 from public.sourcepilot_projects p where p.id=sourcepilot_activity.project_id and p.owner_id=sourcepilot_activity.owner_id));
drop policy draft_versions_read on public.sourcepilot_action_draft_versions;
drop policy draft_versions_from_trigger on public.sourcepilot_action_draft_versions;
create policy draft_versions_read on public.sourcepilot_action_draft_versions for select to authenticated using(public.sourcepilot_project_role(project_id) is not null);
create policy draft_versions_from_trigger on public.sourcepilot_action_draft_versions for insert to authenticated
  with check(pg_catalog.pg_trigger_depth()>0 and public.sourcepilot_project_role(project_id) is not null);

drop policy research_read on public.sourcepilot_research_runs;
drop policy research_create on public.sourcepilot_research_runs;
drop policy research_edit on public.sourcepilot_research_runs;
create policy research_read on public.sourcepilot_research_runs for select to authenticated using(public.sourcepilot_project_role(project_id) is not null);
create policy research_create on public.sourcepilot_research_runs for insert to authenticated
  with check(owner_id=(select auth.uid()) and public.sourcepilot_project_role(project_id) in('owner','buyer'));
create policy research_edit on public.sourcepilot_research_runs for update to authenticated
  using((owner_id=(select auth.uid()) or public.sourcepilot_project_role(project_id)='owner') and public.sourcepilot_project_role(project_id) in('owner','buyer'))
  with check((owner_id=(select auth.uid()) or public.sourcepilot_project_role(project_id)='owner') and public.sourcepilot_project_role(project_id) in('owner','buyer'));
drop policy research_events_read on public.sourcepilot_research_events;
drop policy research_events_create on public.sourcepilot_research_events;
create policy research_events_read on public.sourcepilot_research_events for select to authenticated
  using(exists(select 1 from public.sourcepilot_research_runs r where r.id=run_id));
create policy research_events_create on public.sourcepilot_research_events for insert to authenticated with check(
  exists(select 1 from public.sourcepilot_research_runs r where r.id=run_id and
    (r.owner_id=(select auth.uid()) or public.sourcepilot_project_role(r.project_id)='owner')
    and public.sourcepilot_project_role(r.project_id) in('owner','buyer')));

-- Existing RPCs retain atomic revision checks while accepting authorized buyers.

create or replace function public.sourcepilot_save_optimisation(p_project_id uuid, p_payload jsonb) returns void
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid;
begin
  select input_revision into current_revision from public.sourcepilot_projects
    where id = p_project_id and public.sourcepilot_project_role(id) in ('owner','buyer') for update;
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

create or replace function public.sourcepilot_save_research(p_project_id uuid, p_expected_revision uuid, p_values jsonb) returns void
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid;
begin
  if auth.uid() is null then raise insufficient_privilege using message = 'Authenticated buyer required'; end if;
  select input_revision into current_revision from public.sourcepilot_projects
    where id = p_project_id and public.sourcepilot_project_role(id) in ('owner','buyer') for update;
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

create or replace function public.sourcepilot_update_requirements(p_id uuid, p_requirements jsonb, p_constraints jsonb,
  p_offers jsonb, p_matches jsonb, p_status text, p_expected_revision uuid default null) returns void
language plpgsql security invoker set search_path = '' as $$
declare previous public.sourcepilot_projects;
begin
  select * into previous from public.sourcepilot_projects where id = p_id and public.sourcepilot_project_role(id) in ('owner','buyer') for update;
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

create or replace function public.sourcepilot_start_research(p_project_id uuid, p_run_id uuid,
  p_expected_revision uuid, p_idempotency_key text default null) returns jsonb
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid; previous public.sourcepilot_research_runs; created public.sourcepilot_research_runs;
begin
  select input_revision into current_revision from public.sourcepilot_projects
    where id = p_project_id and public.sourcepilot_project_role(id) in ('owner','buyer') for update;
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

create or replace function public.sourcepilot_pin_draft_approval() returns trigger
language plpgsql security invoker set search_path = '' as $$
declare current_revision uuid;
begin
  select input_revision into current_revision from public.sourcepilot_projects
    where id = new.project_id and public.sourcepilot_project_role(id) is not null;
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

create or replace function public.sourcepilot_record_activity() returns trigger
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
    if public.sourcepilot_project_role(target_project) is null then raise insufficient_privilege using message = 'Project ownership required'; end if;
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
