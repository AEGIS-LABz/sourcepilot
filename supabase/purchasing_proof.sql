-- Controlled integration proof. All test identities and records are rolled back.
-- Run as the migration operator after revision, collaboration and purchasing SQL.
begin;
create temporary table purchasing_proof_context (
 owner_id uuid default gen_random_uuid(),buyer_id uuid default gen_random_uuid(),
 reviewer_id uuid default gen_random_uuid(),outsider_id uuid default gen_random_uuid(),
 project_id uuid default gen_random_uuid(),run_id uuid default gen_random_uuid(),
 plan_id uuid default gen_random_uuid(),draft_id uuid default gen_random_uuid(),
 order_id uuid default gen_random_uuid(),invoice_id uuid default gen_random_uuid()
) on commit drop;
insert into purchasing_proof_context default values;
grant select on purchasing_proof_context to authenticated;
insert into auth.users(id,aud,role,email,raw_app_meta_data,raw_user_meta_data,created_at,updated_at)
select actor.id,'authenticated','authenticated',actor.id::text||'@sourcepilot-proof.invalid',
 '{"provider":"email","providers":["email"]}'::jsonb,'{}'::jsonb,now(),now()
from purchasing_proof_context c,lateral(values(c.owner_id),(c.buyer_id),(c.reviewer_id),(c.outsider_id)) actor(id);

set local role authenticated;
select set_config('request.jwt.claims',jsonb_build_object('sub',owner_id,'role','authenticated')::text,true),
 set_config('request.jwt.claim.sub',owner_id::text,true) from purchasing_proof_context;
insert into public.sourcepilot_projects(id,owner_id,title,source_type,status,requirements_json,constraints_json)
select project_id,owner_id,'Rollback-only purchasing proof','sql_proof','confirmed',
 '[{"id":"proof-requirement","item_name":"Sensor","quantity":2}]'::jsonb,
 '{"claim_itc":false,"require_gst_invoice":true}'::jsonb from purchasing_proof_context;
insert into public.sourcepilot_project_memberships(id,project_id,owner_id,user_id,role)
select gen_random_uuid(),c.project_id,c.owner_id,m.id,m.role from purchasing_proof_context c,
 lateral(values(c.buyer_id,'buyer'),(c.reviewer_id,'reviewer')) m(id,role);
insert into public.sourcepilot_optimisation_runs(id,project_id,solver_status,duration_ms,payload_json)
select c.run_id,c.project_id,'optimal',1,jsonb_build_object('_input_revision',p.input_revision,
 'optimisation_run_id',c.run_id,'project_id',c.project_id,'solver_status','optimal','duration_ms',1,
 'plans',jsonb_build_array(jsonb_build_object('id',c.plan_id,'strategy_name','cheapest_complete',
 'label','Proof complete order','is_recommended',true,'is_partial',false,'decision_readiness','ready',
 'relaxed_constraints','[]'::jsonb,'budget_shortfall_paise',0,'uncovered_requirement_ids','[]'::jsonb,
 'total_known_cost_paise',23600,'total_items_cost_paise',23600,'total_shipping_paise',0,
 'excess_pack_waste_paise',0,'supplier_count',1,'evidence_confirmed_ratio','5/5',
 'evidence_confirmed_fields',5,'evidence_required_fields',5,'unverified_charge_flags','[]'::jsonb,
 'explanation_summary','Controlled rollback-only fixture',
 'line_items',jsonb_build_array(jsonb_build_object('requirement_id','proof-requirement','item_name','Sensor',
   'required_quantity',2,'offer_id','proof-offer','supplier_domain','supplier.example','supplier_name','Proof supplier',
   'offer_title','Sensor','offer_url','https://supplier.example/sensor','packs_to_buy',2,'pack_size',1,
   'units_received',2,'excess_units',0,'effective_pack_price_paise',11800,'line_subtotal_paise',23600,
   'excess_waste_paise',0,'evidence_warnings','[]'::jsonb)),
 'supplier_summaries',jsonb_build_array(jsonb_build_object('supplier_domain','supplier.example',
   'supplier_name','Proof supplier','items_subtotal_paise',23600,'shipping_paise',0,'shipping_unknown',false,
   'supplier_total_paise',23600,'item_count',1)))))
from purchasing_proof_context c join public.sourcepilot_projects p on p.id=c.project_id;
insert into public.sourcepilot_action_drafts(id,project_id,draft_type,subject,body_markdown,user_approved,plan_id,input_revision)
select c.draft_id,c.project_id,'po_draft','Approved controlled handoff','Two sensors; manual supplier handoff only',
 true,c.plan_id,p.input_revision from purchasing_proof_context c join public.sourcepilot_projects p on p.id=c.project_id;

-- A shared buyer can record against the project owner and cannot rewrite prices.
select set_config('request.jwt.claims',jsonb_build_object('sub',buyer_id,'role','authenticated')::text,true),
 set_config('request.jwt.claim.sub',buyer_id::text,true) from purchasing_proof_context;
insert into public.sourcepilot_purchasing_records(id,project_id,owner_id,kind,supplier_domain,reference_key,payload)
select c.order_id,c.project_id,c.owner_id,'purchase_order','supplier.example','ignored-client-reference',
 jsonb_build_object('draft_id',c.draft_id,'plan_id',c.plan_id,
  'draft_snapshot',jsonb_build_object('revision',d.revision),'lines','[{"line_subtotal_paise":0}]'::jsonb)
from purchasing_proof_context c join public.sourcepilot_action_drafts d on d.id=c.draft_id;
do $$begin
 if not exists(select 1 from public.sourcepilot_purchasing_records r join purchasing_proof_context c on r.id=c.order_id
   where r.owner_id=c.owner_id and r.recorded_by=c.buyer_id
     and r.payload->'lines'->0->>'line_subtotal_paise'='23600'
     and (r.payload->'draft_snapshot'->>'user_approved')::boolean) then
   raise exception 'FAIL: approved owner-scoped canonical handoff';
 end if;
end$$;
insert into public.sourcepilot_purchasing_records(id,project_id,owner_id,kind,parent_id,supplier_domain,reference_key,payload)
select gen_random_uuid(),project_id,owner_id,'receipt',order_id,'supplier.example','ignored',
 '{"reference":"GRN1","quantities":{"proof-offer":1}}'::jsonb from purchasing_proof_context;
do $$begin
 begin
  insert into public.sourcepilot_purchasing_records(id,project_id,owner_id,kind,parent_id,supplier_domain,reference_key,payload)
  select gen_random_uuid(),project_id,owner_id,'receipt',order_id,'supplier.example','ignored',
   '{"reference":"GRN-excess","quantities":{"proof-offer":2}}'::jsonb from purchasing_proof_context;
  raise exception 'FAIL: cumulative excess receipt accepted';
 exception when serialization_failure then null;
 end;
end$$;
insert into public.sourcepilot_purchasing_records(id,project_id,owner_id,kind,parent_id,supplier_domain,reference_key,payload)
select gen_random_uuid(),project_id,owner_id,'receipt',order_id,'supplier.example','ignored',
 '{"reference":"GRN2","quantities":{"proof-offer":1}}'::jsonb from purchasing_proof_context;
insert into public.sourcepilot_purchasing_records(id,project_id,owner_id,kind,parent_id,supplier_domain,reference_key,payload)
select invoice_id,project_id,owner_id,'invoice',order_id,'supplier.example','ignored',
 '{"invoice_number":"INV-UNKNOWN","lines":[{"offer_id":"proof-offer","packs":2,"unit_pack_price_paise":null,"tax_inclusive":null,"gst_rate_bps":null}],"shipping_paise":null,"received_quantities_at_record":{"proof-offer":999}}'::jsonb
 from purchasing_proof_context;
do $$begin
 if not exists(select 1 from public.sourcepilot_purchasing_records r join purchasing_proof_context c on r.id=c.invoice_id
  where r.payload->'lines'->0->'unit_pack_price_paise'='null'::jsonb
   and r.payload->'shipping_paise'='null'::jsonb
   and r.payload->'received_quantities_at_record'->>'proof-offer'='2') then
   raise exception 'FAIL: unknown invoice data fabricated or receipt snapshot trusted client';
 end if;
 begin
  update public.sourcepilot_purchasing_records set payload='{}'::jsonb
   where id=(select invoice_id from purchasing_proof_context);
  raise exception 'FAIL: immutable invoice was editable';
 exception when insufficient_privilege then null;
 end;
end$$;
insert into public.sourcepilot_purchasing_records(id,project_id,owner_id,kind,parent_id,supplier_domain,reference_key,payload)
select gen_random_uuid(),project_id,owner_id,'receipt',order_id,'supplier.example','ignored',
 '{"reference":"GRN-spare","quantities":{"proof-offer":1},"exception_reason":"Approved extra spare received"}'::jsonb from purchasing_proof_context;

-- Reviewers can see the shared record, but cannot append a receipt.
select set_config('request.jwt.claims',jsonb_build_object('sub',reviewer_id,'role','authenticated')::text,true),
 set_config('request.jwt.claim.sub',reviewer_id::text,true) from purchasing_proof_context;
do $$begin
 if (select count(*) from public.sourcepilot_purchasing_records where project_id=(select project_id from purchasing_proof_context))<>5 then
  raise exception 'FAIL: reviewer cannot read shared history';
 end if;
 begin
  insert into public.sourcepilot_purchasing_records(id,project_id,owner_id,kind,parent_id,supplier_domain,reference_key,payload)
  select gen_random_uuid(),project_id,owner_id,'receipt',order_id,'supplier.example','ignored',
   '{"reference":"reviewer-forbidden","quantities":{"proof-offer":1},"exception_reason":"Not allowed despite this reason"}'::jsonb from purchasing_proof_context;
  raise exception 'FAIL: reviewer write accepted';
 exception when insufficient_privilege then null;
 end;
end$$;
-- An unrelated registered buyer cannot read the project or its purchasing data.
select set_config('request.jwt.claims',jsonb_build_object('sub',outsider_id,'role','authenticated')::text,true),
 set_config('request.jwt.claim.sub',outsider_id::text,true) from purchasing_proof_context;
do $$begin
 if exists(select 1 from public.sourcepilot_purchasing_records where project_id=(select project_id from purchasing_proof_context)) then
  raise exception 'FAIL: unrelated buyer saw purchasing records';
 end if;
end$$;
reset role;
select 'PASS: approval pin, canonical prices, shared buyer ownership, cumulative receipt cap, explicit exception, invoice unknowns, append-only history, reviewer denial, outsider isolation; all rolled back' as proof;
rollback;
