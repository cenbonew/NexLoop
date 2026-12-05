-- Extraction purpose reads cover both the window and its context at lookup and use.

create or replace function authz.nexloop_message_purpose_basis_for(p_digest text,p_world text,p_tenant text,p_principal text,p_kind text,p_id text) returns jsonb
language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v_purpose text;rule jsonb;v_conversation text;j runtime.jobs;v_claim text;held jsonb;
begin
 if p_kind='Message' then
  select cm.conversation_id into v_conversation from runtime.nexloop_conversation_messages cm
   where cm.tenant_id=p_tenant and cm.world=p_world and cm.message_id=p_id;
  if not found then return null;end if;
 elsif p_kind='Conversation' then v_conversation:=p_id;
 else return null;end if;
 foreach v_purpose in array array['claim_extraction','claim_matching'] loop
  select payload into rule from authz.nexloop_authority_facts where tenant_id=p_tenant and fact_kind='message_purpose_rule' and entity_key=array[p_principal,v_purpose];
  continue when not found or rule->'active' is distinct from 'true'::jsonb or (rule->>'valid_until')::timestamptz<=clock_timestamp()
   or (p_kind='Conversation' and not (rule->'fields' ? 'conversation_id'));
  select payload into held from authz.nexloop_authority_facts where tenant_id=p_tenant and fact_kind='grants'
   and entity_key=array[p_principal,authz.nexloop_message_purpose_action(v_purpose)];
  continue when not found or jsonb_typeof(held->'grants') is distinct from 'array' or jsonb_array_length(held->'grants')=0;
  if v_purpose='claim_extraction' then
   select * into j from runtime.jobs x where x.tenant_id=p_tenant and x.world=p_world and x.queue='claim-extraction' and x.capability_name='NexLoop.event'
    and x.status='running' and x.lease_until>clock_timestamp() and x.lease_credential=p_digest
    and x.normalized_input->>'conversation_id'=v_conversation and (p_kind='Conversation' or x.normalized_input->'message_ids' ? p_id
     or x.normalized_input->'context_message_ids' ? p_id)
    order by x.lease_until desc,x.job_id limit 1;
   if found then
    return jsonb_build_object('mode','purpose','purpose',v_purpose,'fields',rule->'fields','conversation_id',v_conversation,
     'rule_hash',encode(sha256(convert_to(rule::text,'UTF8')),'hex'),'rule_valid_until',rule->>'valid_until',
     'job_id',j.job_id,'fence',j.fencing_token,'lease_until',j.lease_until);
   end if;
  else
   select c.claim_id into v_claim from ontology.nexloop_claims c where c.tenant_id=p_tenant and c.world=p_world and c.conversation_id=v_conversation
    and (p_kind='Conversation' or c.source_message_id=p_id) and authz.nexloop_claim_match_pending(c.tenant_id,c.world,c.claim_id,c.resolution_state)
    order by c.claim_id limit 1;
   if found then
    return jsonb_build_object('mode','purpose','purpose',v_purpose,'fields',rule->'fields','conversation_id',v_conversation,
     'rule_hash',encode(sha256(convert_to(rule::text,'UTF8')),'hex'),'rule_valid_until',rule->>'valid_until','claim_id',v_claim);
   end if;
  end if;
 end loop;
 return null;
end $$;

create or replace function authz.nexloop_assert_purpose_message_read(p_digest text,p_world text,p_claims jsonb) returns jsonb
language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare ident jsonb;tenant text;principal text;basis jsonb:=p_claims->'derivation_basis';v_purpose text;rule jsonb;held jsonb;
 v_kind text;v_id text;v_field text;v_conversation text;m ontology.objects;cm runtime.nexloop_conversation_messages;j runtime.jobs;cl ontology.nexloop_claims;
 v_targets text[];
begin
 v_kind:=substring(p_claims->>'resource_id' from '^eios:(?:object|property):(Message|Conversation)/[a-f0-9]{64}(?:/[a-z_]{1,64})?$');
 v_id:=substring(p_claims->>'resource_id' from '^eios:(?:object|property):(?:Message|Conversation)/([a-f0-9]{64})(?:/[a-z_]{1,64})?$');
 v_field:=substring(p_claims->>'resource_id' from '^eios:property:(?:Message|Conversation)/[a-f0-9]{64}/([a-z_]{1,64})$');
 perform authz.nexloop_lock_credential(p_digest,p_world,p_claims->>'resource_id');
 ident:=authz.nexloop_service_identity_snapshot(p_digest,p_world);
 tenant:=ident->'binding'->>'tenant_id';principal:=ident->'binding'->>'subject_principal_id';v_purpose:=basis->>'purpose';
 if p_claims->>'derivation' is distinct from 'purpose-message-v1' or v_kind is null or v_id is null
  or (p_claims->>'resource_id' like 'eios:property:%') is distinct from (v_field is not null)
  or p_claims->>'tenant_id' is distinct from tenant or p_claims->>'principal_id' is distinct from principal
  or p_claims->>'credential_id' is distinct from ident->'binding'->>'credential_id'
  or p_claims->>'world' is distinct from p_world or p_world is distinct from 'real'
  or p_claims->>'directory_hash' is distinct from ident->>'directory_hash'
  or p_claims->>'resource_id' is distinct from p_claims->>'target_resource' or p_claims->>'operation' is distinct from 'read'
  or p_claims->>'expires_at' is null or (p_claims->>'expires_at')::timestamptz<=clock_timestamp()
  or p_claims->'facts' is distinct from '[]'::jsonb
  or ident->'binding'->>'subject_kind' is distinct from 'service' or (ident->'run_context' is not null and ident->'run_context'<>'null'::jsonb)
  or jsonb_typeof(basis) is distinct from 'object' or v_purpose is null or v_purpose not in ('claim_extraction','claim_matching')
  or (v_purpose='claim_extraction' and (basis->>'job_id' is null or coalesce(basis->>'fence','') !~ '^[0-9]{1,18}$'))
  or (v_purpose='claim_matching' and coalesce(basis->>'claim_id','') !~ '^[0-9a-f]{64}$') then
  raise exception 'purpose message read invalid' using errcode='42501';end if;
 -- Message metadata of the rule; Conversation object (both purposes) and its two
 -- properties only while extracting. Nothing else is ever derived.
 if (v_kind='Message' and v_field is not null and v_field not in ('accepted_at','actor','body','conversation_id','sequence'))
  or (v_kind='Conversation' and v_field is not null and (v_field not in ('consumer_id','owner_principal') or v_purpose<>'claim_extraction')) then
  raise exception 'purpose message field unavailable' using errcode='42501';end if;
 perform set_config('eios.tenant_id',tenant,true);
 -- This principal's configured grants on the object or any of its fields win.
 v_targets:=case v_kind when 'Message' then array['eios:object:Message/'||v_id,'eios:property:Message/'||v_id||'/accepted_at','eios:property:Message/'||v_id||'/actor',
   'eios:property:Message/'||v_id||'/body','eios:property:Message/'||v_id||'/conversation_id','eios:property:Message/'||v_id||'/sequence']
  else array['eios:object:Conversation/'||v_id,'eios:property:Conversation/'||v_id||'/consumer_id','eios:property:Conversation/'||v_id||'/owner_principal'] end;
 if exists(select 1 from authz.nexloop_authority_facts where tenant_id=tenant and fact_kind='grants' and entity_key[1]=principal and entity_key[2]=any(v_targets)) then
  raise exception 'purpose message read superseded' using errcode='42501';end if;
 select payload into rule from authz.nexloop_authority_facts where tenant_id=tenant and fact_kind='message_purpose_rule' and entity_key=array[principal,v_purpose] for share;
 if not found or encode(sha256(convert_to(rule::text,'UTF8')),'hex') is distinct from basis->>'rule_hash'
  or rule->'active' is distinct from 'true'::jsonb or (rule->>'valid_until')::timestamptz<=clock_timestamp()
  or (p_claims->>'expires_at')::timestamptz>(rule->>'valid_until')::timestamptz
  or (v_kind='Message' and v_field is not null and not (rule->'fields' ? v_field))
  or (v_kind='Conversation' and not (rule->'fields' ? 'conversation_id')) then
  raise exception 'purpose message read rule unavailable' using errcode='42501';end if;
 -- The principal still holds EXECUTE on the purpose Action (configured, revocable).
 select payload into held from authz.nexloop_authority_facts where tenant_id=tenant and fact_kind='grants'
  and entity_key=array[principal,authz.nexloop_message_purpose_action(v_purpose)] for share;
 if not found or jsonb_typeof(held->'grants') is distinct from 'array' or jsonb_array_length(held->'grants')=0 then
  raise exception 'purpose message read action revoked' using errcode='42501';end if;
 if v_kind='Message' then
  select * into m from ontology.objects where tenant_id=tenant and world=p_world and type_name='Message' and object_id=v_id for share;
  if not found then raise exception 'purpose message unavailable' using errcode='42501';end if;
  if v_field is not null and not (m.properties ? v_field) then raise exception 'purpose message field unavailable' using errcode='42501';end if;
  -- Accepted inbound (0046 outbox) or a materialized channel-accepted outbound reply (0079).
  perform 1 from runtime.nexloop_message_outbox where tenant_id=tenant and world=p_world and message_id=v_id for share;
  if not found then
   perform 1 from runtime.nexloop_outbound_messages where tenant_id=tenant and world=p_world and message_id=v_id for share;
   -- NX-028 (ruling B): a staff reply written during the author's own takeover is accepted too.
   if not found and not runtime.nexloop_staff_message_accepted(tenant,p_world,v_id) then raise exception 'purpose message not accepted' using errcode='42501';end if;
  end if;
  select * into cm from runtime.nexloop_conversation_messages where tenant_id=tenant and world=p_world and message_id=v_id for share;
  if not found then raise exception 'purpose message conversation changed' using errcode='42501';end if;
  v_conversation:=cm.conversation_id;
 else
  perform 1 from ontology.objects where tenant_id=tenant and world=p_world and type_name='Conversation' and object_id=v_id for share;
  if not found then raise exception 'purpose conversation unavailable' using errcode='42501';end if;
  v_conversation:=v_id;
 end if;
 perform 1 from runtime.nexloop_conversations where tenant_id=tenant and world=p_world and conversation_id=v_conversation for share;
 if not found or basis->>'conversation_id' is distinct from v_conversation then raise exception 'purpose message conversation changed' using errcode='42501';end if;
 if v_purpose='claim_extraction' then
  -- The extraction task this exact credential leases now, referencing this Conversation/Message.
  select * into j from runtime.jobs where tenant_id=tenant and job_id=basis->>'job_id' for share;
  if not found or j.world is distinct from p_world or j.queue is distinct from 'claim-extraction' or j.capability_name is distinct from 'NexLoop.event'
   or j.status is distinct from 'running' or j.lease_until is null or j.lease_until<=clock_timestamp() or j.lease_credential is distinct from p_digest
   or j.fencing_token is distinct from (basis->>'fence')::bigint
   or j.normalized_input->>'conversation_id' is distinct from v_conversation
   or (v_kind='Message' and not coalesce(j.normalized_input->'message_ids' ? v_id,false)
    and not coalesce(j.normalized_input->'context_message_ids' ? v_id,false))
   or (p_claims->>'expires_at')::timestamptz>j.lease_until then
   raise exception 'purpose extraction task unavailable' using errcode='42501';end if;
 else
  -- A Claim of this Conversation still to be matched, citing this Message as its evidence.
  select * into cl from ontology.nexloop_claims where tenant_id=tenant and world=p_world and claim_id=basis->>'claim_id' for share;
  if not found or cl.conversation_id is distinct from v_conversation or (v_kind='Message' and cl.source_message_id is distinct from v_id)
   or not authz.nexloop_claim_match_pending(cl.tenant_id,cl.world,cl.claim_id,cl.resolution_state) then
   raise exception 'purpose matching claim unavailable' using errcode='42501';end if;
 end if;
 if (p_claims->>'expires_at')::timestamptz<=clock_timestamp() then raise exception 'purpose message read expired' using errcode='42501';end if;
 return ident->'binding';
end $$;
