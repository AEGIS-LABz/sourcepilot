-- Transactional integration proof: no QA accounts or procurement rows are retained.
begin;
insert into auth.users(id,email,role,aud) values
 ('00000000-0000-4000-8000-0000000000a1','buyer-a@sourcepilot-test.invalid','authenticated','authenticated'),
 ('00000000-0000-4000-8000-0000000000b2','buyer-b@sourcepilot-test.invalid','authenticated','authenticated');
set local role authenticated;
select set_config('request.jwt.claims','{"sub":"00000000-0000-4000-8000-0000000000a1","role":"authenticated"}',true);
insert into public.sourcepilot_projects(id,title,source_type) values
 ('00000000-0000-4000-8000-000000000001','RLS isolation proof','test');
insert into public.sourcepilot_action_drafts(id,project_id,draft_type,subject,body_markdown,user_approved) values
 ('00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','rfq','QA RFQ','Please confirm shipping.',true);
select public.sourcepilot_save_optimisation('00000000-0000-4000-8000-000000000001',
 '{"optimisation_run_id":"00000000-0000-4000-8000-000000000003","solver_status":"optimal","duration_ms":1}');
insert into public.sourcepilot_rescue_scenarios(id,project_id,payload_json) values
 ('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000001','{}');
do $$ begin
  if (select count(*) from public.sourcepilot_projects) <> 1 then raise exception 'Owner cannot read own project'; end if;
  if (select count(*) from public.sourcepilot_optimisation_runs) <> 1 then raise exception 'Owner cannot read own plan'; end if;
  if (select count(*) from public.sourcepilot_activity) < 4 then raise exception 'Activity triggers did not record writes'; end if;
  begin
    insert into public.sourcepilot_activity(owner_id,project_id,event_type) values
     ('00000000-0000-4000-8000-0000000000a1','00000000-0000-4000-8000-000000000001','forged');
    raise exception 'Direct audit insertion was allowed';
  exception when insufficient_privilege then null; end;
end $$;
select public.sourcepilot_update_requirements('00000000-0000-4000-8000-000000000001',
 '[{"id":"r","item_name":"Sensor","quantity":1}]','{}','{}','{}','confirmed');
do $$ begin
  if not exists(select 1 from public.sourcepilot_action_drafts where invalidated_at is not null and not user_approved)
    then raise exception 'Requirement edit failed to invalidate approval'; end if;
  if (select count(*) from public.sourcepilot_optimisation_runs) <> 1 then raise exception 'Historical plan was removed'; end if;
end $$;
select set_config('request.jwt.claims','{"sub":"00000000-0000-4000-8000-0000000000b2","role":"authenticated"}',true);
do $$ declare changed integer; begin
  if exists(select 1 from public.sourcepilot_projects) then raise exception 'Cross-buyer project read'; end if;
  if exists(select 1 from public.sourcepilot_action_drafts) then raise exception 'Cross-buyer draft read'; end if;
  if exists(select 1 from public.sourcepilot_optimisation_runs) then raise exception 'Cross-buyer plan read'; end if;
  if exists(select 1 from public.sourcepilot_rescue_scenarios) then raise exception 'Cross-buyer rescue read'; end if;
  if exists(select 1 from public.sourcepilot_activity) then raise exception 'Cross-buyer activity read'; end if;
  update public.sourcepilot_projects set title='not permitted' where id='00000000-0000-4000-8000-000000000001';
  get diagnostics changed = row_count;
  if changed <> 0 then raise exception 'Cross-buyer project write'; end if;
  begin
    insert into public.sourcepilot_action_drafts(id,project_id,draft_type,subject,body_markdown) values
     ('00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000001','rfq','Bad','Bad');
    raise exception 'Cross-buyer child insertion was allowed';
  exception when insufficient_privilege then null; end;
  begin
    perform public.sourcepilot_save_optimisation('00000000-0000-4000-8000-000000000001','{}');
    raise exception 'Cross-buyer RPC was allowed';
  exception when insufficient_privilege then null; end;
end $$;
set local role anon;
do $$ begin
  begin
    perform 1 from public.sourcepilot_projects;
    raise exception 'Anonymous project read was allowed';
  exception when insufficient_privilege then null; end;
end $$;
reset role;
select 'PASS: owner access, cross-buyer denial, anonymous denial, activity provenance, approval invalidation and immutable snapshots' as verification;
rollback;
