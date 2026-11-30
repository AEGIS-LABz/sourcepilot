-- Preserve recipient-only notification SELECT policies.
-- PostgreSQL INSERT ON CONFLICT checks SELECT visibility even for a fresh row.
-- A buyer may record an alert for another project member but must never read it.
-- Catch only the deterministic alert PK duplicate; other errors still roll back
-- the complete observation+notifications transaction.
create or replace function public.sourcepilot_record_source_observation(p_observation jsonb, p_notifications jsonb default '[]')
returns boolean language plpgsql security invoker set search_path='' as $$
declare added integer; alert jsonb; conflicting_constraint text;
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
    begin
    insert into public.sourcepilot_source_notifications(id,project_id,owner_id,buyer_id,watch_id,observation_id,payload_json,created_at)
    values ((alert->>'id')::uuid,(alert->>'project_id')::uuid,(alert->>'owner_id')::uuid,(alert->>'buyer_id')::uuid,
      (alert->>'watch_id')::uuid,(alert->>'observation_id')::uuid,alert->'payload_json',(alert->>'created_at')::timestamptz)
    ;
    exception when unique_violation then
      get stacked diagnostics conflicting_constraint=constraint_name;
      if conflicting_constraint is distinct from 'sourcepilot_source_notifications_pkey' then
        raise;
      end if;
      -- A deterministic alert ID already exists. Do not SELECT its private payload.
    end;
  end loop;
  return added>0;
end;
$$;
revoke all on function public.sourcepilot_record_source_observation(jsonb,jsonb) from public;
grant execute on function public.sourcepilot_record_source_observation(jsonb,jsonb) to authenticated;
