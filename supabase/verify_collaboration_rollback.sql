-- Rollback-only live database proof. Creates synthetic Auth rows and removes ALL changes.
-- Inspect auth.users triggers first; do not run if custom triggers have external side effects.
begin;

insert into auth.users(id,aud,role,email,email_confirmed_at) values('23338d29-63fb-49e4-83c2-4c825a9800ff','authenticated','authenticated','sourcepilot-rls-23338d29-63fb-49e4-83c2-4c825a9800ff@example.invalid',now());

insert into auth.users(id,aud,role,email,email_confirmed_at) values('05eb0b7a-44ed-4ef1-b47d-3fcf5e370df0','authenticated','authenticated','sourcepilot-rls-05eb0b7a-44ed-4ef1-b47d-3fcf5e370df0@example.invalid',now());

insert into auth.users(id,aud,role,email,email_confirmed_at) values('2a18eee7-9771-41e3-9f7d-ecfa24130920','authenticated','authenticated','sourcepilot-rls-2a18eee7-9771-41e3-9f7d-ecfa24130920@example.invalid',now());

insert into auth.users(id,aud,role,email,email_confirmed_at) values('e8e267cc-df1b-4e34-bf33-c0f5949a2d18','authenticated','authenticated','sourcepilot-rls-e8e267cc-df1b-4e34-bf33-c0f5949a2d18@example.invalid',now());

insert into auth.users(id,aud,role,email,email_confirmed_at) values('3ea901fe-cc71-4988-be02-f4100544a307','authenticated','authenticated','sourcepilot-rls-3ea901fe-cc71-4988-be02-f4100544a307@example.invalid',now());

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','23338d29-63fb-49e4-83c2-4c825a9800ff',true); select set_config('request.jwt.claims','{"sub":"23338d29-63fb-49e4-83c2-4c825a9800ff","role":"authenticated","email":"sourcepilot-rls-23338d29-63fb-49e4-83c2-4c825a9800ff@example.invalid"}',true);

insert into public.sourcepilot_projects(id,owner_id,title,source_type) values('c9cd7dce-e10d-474e-84ee-c6244019022f','23338d29-63fb-49e4-83c2-4c825a9800ff','RLS proof','audit_test');

insert into public.sourcepilot_action_drafts(id,project_id,draft_type,subject,body_markdown) values('4fb44492-773a-47f1-980d-d96de21d3690','c9cd7dce-e10d-474e-84ee-c6244019022f','rfq','RLS proof','Please confirm shipping');

insert into public.sourcepilot_project_invites(id,project_id,owner_id,recipient_email,role,token_hash,expires_at) values('b76c8655-193d-49cd-9fb8-9d16d8f8b480','c9cd7dce-e10d-474e-84ee-c6244019022f','23338d29-63fb-49e4-83c2-4c825a9800ff','sourcepilot-rls-2a18eee7-9771-41e3-9f7d-ecfa24130920@example.invalid','reviewer',repeat('a',64),now()+interval '1 day');

insert into public.sourcepilot_project_invites(id,project_id,owner_id,recipient_email,role,token_hash,expires_at) values('65f3257a-679c-451a-9a57-39f1f880d527','c9cd7dce-e10d-474e-84ee-c6244019022f','23338d29-63fb-49e4-83c2-4c825a9800ff','sourcepilot-rls-e8e267cc-df1b-4e34-bf33-c0f5949a2d18@example.invalid','approver',repeat('b',64),now()+interval '1 day');

insert into public.sourcepilot_project_invites(id,project_id,owner_id,recipient_email,role,token_hash,expires_at) values('6512f6aa-3f5c-4709-89a5-1036c251f879','c9cd7dce-e10d-474e-84ee-c6244019022f','23338d29-63fb-49e4-83c2-4c825a9800ff','sourcepilot-rls-05eb0b7a-44ed-4ef1-b47d-3fcf5e370df0@example.invalid','buyer',repeat('c',64),now()+interval '1 day');

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','05eb0b7a-44ed-4ef1-b47d-3fcf5e370df0',true); select set_config('request.jwt.claims','{"sub":"05eb0b7a-44ed-4ef1-b47d-3fcf5e370df0","role":"authenticated","email":"sourcepilot-rls-05eb0b7a-44ed-4ef1-b47d-3fcf5e370df0@example.invalid"}',true);

select public.sourcepilot_accept_project_invite(repeat('c',64));
update public.sourcepilot_projects set title='Buyer updated title' where id='c9cd7dce-e10d-474e-84ee-c6244019022f';
select public.sourcepilot_save_research('c9cd7dce-e10d-474e-84ee-c6244019022f',(select input_revision from public.sourcepilot_projects where id='c9cd7dce-e10d-474e-84ee-c6244019022f'),'{"offers_json":{},"matches_json":{},"status":"researched"}'::jsonb);
do $$ declare denied boolean:=false; begin if public.sourcepilot_project_role('c9cd7dce-e10d-474e-84ee-c6244019022f') is distinct from 'buyer' then raise exception 'buyer role missing'; end if; begin insert into public.sourcepilot_action_drafts(id,project_id,draft_type,subject,body_markdown,user_approved) values(gen_random_uuid(),'c9cd7dce-e10d-474e-84ee-c6244019022f','rfq','Buyer self approval','Not permitted',true); exception when insufficient_privilege then denied:=true; end; if not denied then raise exception 'buyer approved own draft'; end if; end $$;

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','3ea901fe-cc71-4988-be02-f4100544a307',true); select set_config('request.jwt.claims','{"sub":"3ea901fe-cc71-4988-be02-f4100544a307","role":"authenticated","email":"sourcepilot-rls-3ea901fe-cc71-4988-be02-f4100544a307@example.invalid"}',true);

do $$ begin if exists(select 1 from public.sourcepilot_projects where id='c9cd7dce-e10d-474e-84ee-c6244019022f') then raise exception 'stranger could read project'; end if; if public.sourcepilot_accept_project_invite(repeat('a',64)) is not null then raise exception 'wrong recipient accepted invitation'; end if; end $$;

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','2a18eee7-9771-41e3-9f7d-ecfa24130920',true); select set_config('request.jwt.claims','{"sub":"2a18eee7-9771-41e3-9f7d-ecfa24130920","role":"authenticated","email":"sourcepilot-rls-2a18eee7-9771-41e3-9f7d-ecfa24130920@example.invalid"}',true);

select public.sourcepilot_accept_project_invite(repeat('a',64));

do $$ begin if public.sourcepilot_project_role('c9cd7dce-e10d-474e-84ee-c6244019022f') is distinct from 'reviewer' then raise exception 'reviewer role missing'; end if; update public.sourcepilot_projects set title='forged' where id='c9cd7dce-e10d-474e-84ee-c6244019022f'; if found then raise exception 'reviewer edited project'; end if; end $$;

insert into public.sourcepilot_project_comments(id,project_id,author_id,body) values(gen_random_uuid(),'c9cd7dce-e10d-474e-84ee-c6244019022f','2a18eee7-9771-41e3-9f7d-ecfa24130920','RLS comment proof');

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','e8e267cc-df1b-4e34-bf33-c0f5949a2d18',true); select set_config('request.jwt.claims','{"sub":"e8e267cc-df1b-4e34-bf33-c0f5949a2d18","role":"authenticated","email":"sourcepilot-rls-e8e267cc-df1b-4e34-bf33-c0f5949a2d18@example.invalid"}',true);

select public.sourcepilot_accept_project_invite(repeat('b',64));

update public.sourcepilot_action_drafts set user_approved=true,approval_request_nonce=gen_random_uuid() where id='4fb44492-773a-47f1-980d-d96de21d3690';

do $$ declare denied boolean:=false; begin if not exists(select 1 from public.sourcepilot_action_drafts where id='4fb44492-773a-47f1-980d-d96de21d3690' and user_approved and approved_by='e8e267cc-df1b-4e34-bf33-c0f5949a2d18') then raise exception 'approver signoff failed'; end if; begin update public.sourcepilot_action_drafts set body_markdown='forged',user_approved=true,approval_request_nonce=gen_random_uuid() where id='4fb44492-773a-47f1-980d-d96de21d3690'; exception when insufficient_privilege then denied:=true; end; if not denied then raise exception 'approver edited content'; end if; denied:=false; begin update public.sourcepilot_action_drafts set invalidated_at=now(),user_approved=false where id=(select id from public.sourcepilot_action_drafts limit 1); exception when insufficient_privilege then denied:=true; end; if not denied then raise exception 'approver invalidated draft'; end if; end $$;

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','23338d29-63fb-49e4-83c2-4c825a9800ff',true); select set_config('request.jwt.claims','{"sub":"23338d29-63fb-49e4-83c2-4c825a9800ff","role":"authenticated","email":"sourcepilot-rls-23338d29-63fb-49e4-83c2-4c825a9800ff@example.invalid"}',true);

delete from public.sourcepilot_project_memberships where project_id='c9cd7dce-e10d-474e-84ee-c6244019022f' and user_id='2a18eee7-9771-41e3-9f7d-ecfa24130920';

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','2a18eee7-9771-41e3-9f7d-ecfa24130920',true); select set_config('request.jwt.claims','{"sub":"2a18eee7-9771-41e3-9f7d-ecfa24130920","role":"authenticated","email":"sourcepilot-rls-2a18eee7-9771-41e3-9f7d-ecfa24130920@example.invalid"}',true);

do $$ begin if exists(select 1 from public.sourcepilot_projects where id='c9cd7dce-e10d-474e-84ee-c6244019022f') then raise exception 'revocation did not remove access'; end if; if public.sourcepilot_accept_project_invite(repeat('a',64)) is not null then raise exception 'used invitation replay succeeded'; end if; end $$;

reset role; set local role authenticated; select set_config('request.jwt.claim.sub','23338d29-63fb-49e4-83c2-4c825a9800ff',true); select set_config('request.jwt.claims','{"sub":"23338d29-63fb-49e4-83c2-4c825a9800ff","role":"authenticated","email":"sourcepilot-rls-23338d29-63fb-49e4-83c2-4c825a9800ff@example.invalid"}',true);

do $$ declare first uuid; second uuid; begin first:=public.sourcepilot_reserve_provider_credits(5,5); second:=public.sourcepilot_reserve_provider_credits(5,5); if first is null or second is not null then raise exception 'daily reservation limit failed'; end if; end $$;

reset role; select 'RLS, invitation, approval, revocation and quota proofs passed; all changes rolled back' as result; rollback;
