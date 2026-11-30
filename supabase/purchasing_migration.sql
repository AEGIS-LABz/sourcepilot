-- Buyer-owned append-only handoffs, receipts, invoice inputs and observations.
-- Requires the revision/approval migration. No service-role application access.
create table public.sourcepilot_purchasing_records (
  id uuid primary key,
  project_id uuid not null references public.sourcepilot_projects(id) on delete cascade,
  owner_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  recorded_by uuid default auth.uid() references auth.users(id) on delete set null,
  kind text not null check(kind in ('purchase_order','receipt','invoice','supplier_observation')),
  parent_id uuid references public.sourcepilot_purchasing_records(id),
  supplier_domain text not null check(supplier_domain ~ '^[A-Za-z0-9.-]{1,253}$'),
  reference_key text not null check(char_length(reference_key) between 1 and 400),
  payload jsonb not null check(jsonb_typeof(payload)='object'),
  created_at timestamptz not null default now(),
  unique(owner_id,project_id,kind,reference_key)
);
create index sourcepilot_purchasing_owner_project on public.sourcepilot_purchasing_records(owner_id,project_id,created_at);
create index sourcepilot_purchasing_parent on public.sourcepilot_purchasing_records(parent_id);
alter table public.sourcepilot_purchasing_records enable row level security;
revoke all on public.sourcepilot_purchasing_records from public,anon,authenticated;
grant select,insert on public.sourcepilot_purchasing_records to authenticated;
create policy purchasing_read on public.sourcepilot_purchasing_records for select to authenticated
 using(exists(select 1 from public.sourcepilot_projects p where p.id=sourcepilot_purchasing_records.project_id
   and p.owner_id=sourcepilot_purchasing_records.owner_id));
create policy purchasing_insert on public.sourcepilot_purchasing_records for insert to authenticated
 with check(recorded_by=(select auth.uid()) and public.sourcepilot_project_role(project_id) in ('owner','buyer')
   and exists(select 1 from public.sourcepilot_projects p where p.id=sourcepilot_purchasing_records.project_id
     and p.owner_id=sourcepilot_purchasing_records.owner_id));

create function public.sourcepilot_validate_purchasing_record() returns trigger
language plpgsql security invoker set search_path='' as $$
declare
  project public.sourcepilot_projects;
  draft public.sourcepilot_action_drafts;
  parent public.sourcepilot_purchasing_records;
  latest_run jsonb;
  plan jsonb;
  item jsonb;
  approved_lines jsonb;
  pair record;
  ordered_units bigint;
  previous_units bigint;
  received jsonb;
  billed jsonb;
begin
  if auth.uid() is null then
    raise exception 'Authenticated record owner required' using errcode='42501';
  end if;
  select * into project from public.sourcepilot_projects where id=new.project_id for update;
  if not found then raise exception 'Project unavailable' using errcode='42501'; end if;
  if new.owner_id is distinct from project.owner_id then
    raise exception 'Record ownership must match its project' using errcode='42501';
  end if;
  new.recorded_by:=auth.uid();
  if coalesce(public.sourcepilot_project_role(new.project_id),'') not in ('owner','buyer') then
    raise exception 'Buyer permission required' using errcode='42501';
  end if;
  new.created_at:=now();
  if new.kind='purchase_order' then
    if new.parent_id is not null then raise exception 'PO cannot have a parent' using errcode='40001'; end if;
    select * into draft from public.sourcepilot_action_drafts
      where id=(new.payload->>'draft_id')::uuid and project_id=new.project_id;
    if not found or not draft.user_approved or draft.invalidated_at is not null
      or draft.draft_type not in ('po_draft','approval_summary')
      or draft.input_revision is distinct from project.input_revision
      or draft.plan_id::text is distinct from new.payload->>'plan_id'
      or draft.revision::text is distinct from new.payload->'draft_snapshot'->>'revision' then
      raise exception 'Current matching approved PO draft required' using errcode='40001';
    end if;
    select payload_json into latest_run from public.sourcepilot_optimisation_runs
      where project_id=new.project_id order by created_at desc,id desc limit 1;
    if latest_run->>'_input_revision' is distinct from project.input_revision::text then
      raise exception 'Plan inputs superseded' using errcode='40001';
    end if;
    select value into plan from jsonb_array_elements(latest_run->'plans')
      where value->>'id'=draft.plan_id::text;
    if plan is null then raise exception 'Selected plan superseded' using errcode='40001'; end if;
    if (coalesce(plan->>'decision_readiness','needs_verification')<>'ready'
       or coalesce((plan->>'is_partial')::boolean,false)
       or jsonb_array_length(coalesce(plan->'unverified_charge_flags','[]'))>0)
       and char_length(btrim(coalesce(new.payload->>'exception_reason','')))<10 then
      raise exception 'Explicit condition exception reason required' using errcode='40001';
    end if;
    select jsonb_agg(value) into approved_lines from jsonb_array_elements(plan->'line_items')
      where value->>'supplier_domain'=new.supplier_domain;
    if approved_lines is null then raise exception 'Supplier outside plan' using errcode='40001'; end if;
    new.reference_key:=draft.id::text||':'||draft.revision::text||':'||new.supplier_domain;
    new.payload:=jsonb_build_object('plan_id',draft.plan_id,'draft_id',draft.id,'input_revision',project.input_revision,
      'draft_snapshot',jsonb_build_object('id',draft.id,'draft_type',draft.draft_type,'subject',draft.subject,
        'body_markdown',draft.body_markdown,'cited_urls',draft.cited_urls,'user_approved',draft.user_approved,
        'plan_id',draft.plan_id,'input_revision',draft.input_revision,'approved_by',draft.approved_by,
        'approved_at',draft.approved_at,'revision',draft.revision),
      'plan_snapshot',plan,'constraints',project.constraints_json,'lines',approved_lines,
      'exception_reason',new.payload->>'exception_reason','status','manual_handoff');
  elsif new.kind in ('receipt','invoice') then
    select * into parent from public.sourcepilot_purchasing_records where id=new.parent_id
      and project_id=new.project_id and owner_id=project.owner_id and kind='purchase_order' for update;
    if not found or parent.supplier_domain<>new.supplier_domain then
      raise exception 'Matching purchase order required' using errcode='40001';
    end if;
    if new.kind='receipt' then
      if jsonb_typeof(new.payload->'quantities') is distinct from 'object'
        or char_length(btrim(coalesce(new.payload->>'reference',''))) not between 1 and 100 then
        raise exception 'Receipt quantities/reference required' using errcode='40001';
      end if;
      if (select count(*) from jsonb_each(new.payload->'quantities')) not between 1 and 200 then
        raise exception 'Receipt requires 1 to 200 item quantities' using errcode='40001';
      end if;
      for pair in select key,value from jsonb_each(new.payload->'quantities') loop
        if jsonb_typeof(pair.value)<>'number' or pair.value::text !~ '^[0-9]+$'
           or pair.value::text::numeric not between 1 and 1000000 then
          raise exception 'Positive whole receipt quantity required' using errcode='40001';
        end if;
        select (value->>'units_received')::bigint into ordered_units from jsonb_array_elements(parent.payload->'lines')
          where value->>'offer_id'=pair.key;
        if ordered_units is null then raise exception 'Receipt item outside order' using errcode='40001'; end if;
        select coalesce(sum((payload->'quantities'->>pair.key)::bigint),0) into previous_units
          from public.sourcepilot_purchasing_records where parent_id=parent.id and kind='receipt' and owner_id=project.owner_id;
        if previous_units+pair.value::text::bigint>ordered_units
          and char_length(btrim(coalesce(new.payload->>'exception_reason','')))<10 then
          raise exception 'Received quantity exceeds order; explicit exception required' using errcode='40001';
        end if;
      end loop;
      new.reference_key:=parent.id::text||':'||btrim(new.payload->>'reference');
      new.payload:=jsonb_build_object('quantities',new.payload->'quantities','reference',btrim(new.payload->>'reference'),
        'exception_reason',new.payload->>'exception_reason');
    else
      if jsonb_typeof(new.payload->'lines') is distinct from 'array'
        or char_length(btrim(coalesce(new.payload->>'invoice_number',''))) not between 1 and 100
        or jsonb_array_length(new.payload->'lines') not between 1 and 200 then
        raise exception 'Invoice number and lines required' using errcode='40001';
      end if;
      if (select count(distinct value->>'offer_id') from jsonb_array_elements(new.payload->'lines'))
        <>jsonb_array_length(new.payload->'lines') then raise exception 'Duplicate invoice items' using errcode='40001'; end if;
      for item in select value from jsonb_array_elements(new.payload->'lines') loop
        if not exists(select 1 from jsonb_array_elements(parent.payload->'lines') where value->>'offer_id'=item->>'offer_id')
          or coalesce(item->>'packs','') !~ '^[0-9]+$'
          or (item->>'packs')::numeric not between 1 and 1000000 then
          raise exception 'Valid ordered item and positive pack count required' using errcode='40001';
        end if;
        if item->>'unit_pack_price_paise' is not null and
           (jsonb_typeof(item->'unit_pack_price_paise')<>'number' or item->>'unit_pack_price_paise' !~ '^[0-9]+$'
            or (item->>'unit_pack_price_paise')::numeric>1000000000000) then
          raise exception 'Invalid invoice price' using errcode='40001';
        end if;
        if item->>'gst_rate_bps' is not null and
           (jsonb_typeof(item->'gst_rate_bps')<>'number' or item->>'gst_rate_bps' !~ '^[0-9]+$'
            or (item->>'gst_rate_bps')::numeric>10000) then
          raise exception 'Invalid invoice GST rate' using errcode='40001';
        end if;
        if item->>'tax_inclusive' is not null and jsonb_typeof(item->'tax_inclusive')<>'boolean' then
          raise exception 'Invalid invoice tax basis' using errcode='40001';
        end if;
      end loop;
      if new.payload->>'shipping_paise' is not null and
        (jsonb_typeof(new.payload->'shipping_paise')<>'number' or new.payload->>'shipping_paise' !~ '^[0-9]+$'
        or (new.payload->>'shipping_paise')::numeric>1000000000000) then
        raise exception 'Invalid invoice shipping' using errcode='40001';
      end if;
      select coalesce(jsonb_object_agg(offer_id,units),'{}') into received from
        (select q.key offer_id,sum(q.value::text::bigint) units from public.sourcepilot_purchasing_records r,
         lateral jsonb_each(r.payload->'quantities') q where r.parent_id=parent.id and r.kind='receipt'
         and r.owner_id=project.owner_id group by q.key) totals;
      select coalesce(jsonb_object_agg(offer_id,units),'{}') into billed from
        (select il.value->>'offer_id' offer_id,sum((il.value->>'packs')::bigint*(ol.value->>'pack_size')::bigint) units
         from public.sourcepilot_purchasing_records r,lateral jsonb_array_elements(r.payload->'lines') il,
         lateral jsonb_array_elements(parent.payload->'lines') ol
         where r.parent_id=parent.id and r.kind='invoice' and r.owner_id=project.owner_id
         and il.value->>'offer_id'=ol.value->>'offer_id' group by il.value->>'offer_id') totals;
      new.reference_key:=parent.id::text||':'||btrim(new.payload->>'invoice_number');
      new.payload:=jsonb_build_object('invoice_number',btrim(new.payload->>'invoice_number'),'lines',new.payload->'lines',
        'shipping_paise',new.payload->'shipping_paise','received_quantities_at_record',received,'billed_quantities_before_record',billed);
    end if;
  else
    if new.parent_id is not null or char_length(btrim(coalesce(new.payload->>'notes','')))<5
      or char_length(btrim(coalesce(new.payload->>'reference',''))) not between 1 and 100 then
      raise exception 'Supplier observation needs a source reference and descriptive notes' using errcode='40001';
    end if;
    if new.payload->>'source_url' is not null and new.payload->>'source_url' !~ '^https?://[^[:space:]]+$' then
      raise exception 'Observation source must be a public HTTP(S) URL' using errcode='40001';
    end if;
    if new.payload->>'quality_rating' is null and new.payload->>'delivery_days' is null then
      raise exception 'Observed delivery time or quality rating required' using errcode='40001';
    end if;
    if new.payload->>'quality_rating' is not null and
      (jsonb_typeof(new.payload->'quality_rating')<>'number' or new.payload->>'quality_rating' !~ '^[0-9]+$'
       or (new.payload->>'quality_rating')::numeric not between 1 and 5) then
      raise exception 'Quality rating must be 1 to 5' using errcode='40001';
    end if;
    if new.payload->>'delivery_days' is not null and
      (jsonb_typeof(new.payload->'delivery_days')<>'number' or new.payload->>'delivery_days' !~ '^[0-9]+$'
       or (new.payload->>'delivery_days')::numeric not between 0 and 3650) then
      raise exception 'Delivery time must be 0 to 3650 whole days' using errcode='40001';
    end if;
    new.reference_key:=btrim(new.payload->>'reference');
    new.payload:=new.payload||jsonb_build_object('extraction_method','user_provided');
  end if;
  return new;
end;
$$;
revoke all on function public.sourcepilot_validate_purchasing_record() from public,anon,authenticated;
create trigger sourcepilot_purchasing_validate before insert on public.sourcepilot_purchasing_records
 for each row execute function public.sourcepilot_validate_purchasing_record();
