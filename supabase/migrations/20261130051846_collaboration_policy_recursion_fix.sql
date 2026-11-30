-- Follow-up to the applied collaboration migration.
-- Keep the owner check behind the non-inlined invoker function. A direct project
-- subquery in this INSERT policy recursively expands projects -> memberships RLS.
drop policy memberships_create on public.sourcepilot_project_memberships;
create policy memberships_create on public.sourcepilot_project_memberships for insert to authenticated with check(
  (owner_id=(select auth.uid()) and public.sourcepilot_project_role(project_id)='owner')
  or (user_id=(select auth.uid()) and exists(
    select 1 from public.sourcepilot_project_invites i
    where i.project_id=sourcepilot_project_memberships.project_id
      and i.owner_id=sourcepilot_project_memberships.owner_id
      and i.recipient_email=(select private.sourcepilot_verified_email())
      and i.role=sourcepilot_project_memberships.role
      and i.accepted_at is null and i.revoked_at is null and i.expires_at>now())));
