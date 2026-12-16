"""Exact ADR-050 changes to existing functions, reversed by the copy guard."""
EDITS = {
    "runtime.nexloop_schema_change_valid": [
        [
            " select coalesce(case p_operation",
            " select coalesce(case p_operation\n  when 'add_relation_type' then p_type~'^[a-z][a-z0-9_]{0,63}$'\n   and (select array_agg(k order by k) from jsonb_object_keys(p_change) k)=array['cardinality','inverse_name','source_type','target_type']\n   and p_change->>'inverse_name'~'^[a-z][a-z0-9_]{0,63}$' and p_change->>'inverse_name'<>p_type\n   and p_change->>'source_type'~'^[A-Za-z][A-Za-z0-9_]{0,127}$' and p_change->>'target_type'~'^[A-Za-z][A-Za-z0-9_]{0,127}$'\n   and p_change->>'cardinality' in ('one_to_one','one_to_many','many_to_one','many_to_many')"
        ]
    ],
    "ontology.nexloop_candidate_merge_effects": [
        [
            "if cand.kind not in ('property','vocabulary_value','object_type')",
            "if cand.kind not in ('property','vocabulary_value','object_type','relation_type')"
        ],
        [
            " select array_agg(substr(x,7))",
            " if cand.kind='relation_type' then return jsonb_build_object('alias_id',v_alias,'claims','[]'::jsonb);end if;\n select array_agg(substr(x,7))"
        ]
    ],
    "authz.nexloop_read_candidate_glue": [
        [
            " elsif c->>'verb'='aliases' then",
            " elsif c->>'verb'='relation_targets' then\n  return coalesce((select jsonb_object_agg('eios:relation_type:'||r.relation_name,jsonb_build_array(r.relation_name))\n   from ontology.nexloop_candidate_definitions d join ontology.relation_type_versions r on r.tenant_id=d.tenant_id\n   where d.tenant_id=t and d.world=p_world and d.candidate_id=c->>'candidate_id' and d.kind='relation_type' and d.status='staged'\n    and ontology.nexloop_relation_matches(d.candidate->'proposed',r.definition)\n    and r.version=(select max(v.version) from ontology.relation_type_versions v where v.tenant_id=t and v.relation_name=r.relation_name)),'{}'::jsonb);\n elsif c->>'verb'='aliases' then"
        ]
    ],
    "authz.nexloop_record_candidate_glue": [
        [
            " if c->>'to'='repoint' then",
            " if cand.kind='relation_type' and c->>'to' is distinct from 'pending_review' then\n  raise exception 'relation requires review' using errcode='42501';end if;\n if c->>'to'='repoint' then"
        ],
        [
            "cand.kind<>'object_instance'",
            "cand.kind not in ('object_instance','relation_type')"
        ]
    ],
    "authz.nexloop_read_review_candidate": [
        [
            "  'evidence',(select",
            "  'relation_approved',x.kind='relation_type' and x.status_reason='awaiting_schema_proposal',\n  'evidence',(select"
        ]
    ],
    "authz.nexloop_read_review_merge_targets": [
        [
            "   group by d.ref",
            "   group by d.ref\n   union all\n   select 'eios:relation_type:'||r.relation_name,r.relation_name,\n    strpos(lower(r.relation_name),needle)>0 or strpos(lower(r.definition->>'inverse_name'),needle)>0\n   from ontology.relation_type_versions r where x.kind='relation_type' and r.tenant_id=t\n    and ontology.nexloop_relation_matches(x.candidate->'proposed',r.definition)\n    and r.version=(select max(v.version) from ontology.relation_type_versions v where v.tenant_id=t and v.relation_name=r.relation_name)"
        ]
    ],
    "authz.nexloop_review_decide_v0082": [
        [
            "  if x.kind not in",
            "  if x.kind='relation_type' then\n   if exists(select 1 from ontology.nexloop_claims cl where cl.tenant_id=t and cl.world=p_world and 'claim:'||cl.claim_id=any(x.dependent_claims)\n    and (cl.value ? 'erased' or runtime.nexloop_consumer_erasing(t,p_world,cl.consumer_id))) then\n    raise exception 'source erased' using errcode='42501';end if;\n   owner:='relation_type';\n   select ontology.nexloop_relation_matches(x.candidate->'proposed',r.definition) into target_ok\n    from ontology.relation_type_versions r where r.tenant_id=t and 'eios:relation_type:'||r.relation_name=c->>'merge_target_ref'\n    order by version desc limit 1;\n  else\n  if x.kind not in"
        ],
        [
            "   into target_ok;",
            "   into target_ok;\n  end if;"
        ],
        [
            "  outcome:='merged';reflow:='pending';",
            "  outcome:='merged';reflow:=case when x.kind='relation_type' then 'done' else 'pending' end;\n elsif x.kind='relation_type' then\n  gates:=ontology.nexloop_relation_candidate_gates(t,x,x.candidate->'proposed'->>'name',\n   (x.candidate->'proposed')-'name'-'display_name',false);\n  if p_world<>'real' then gates:=array['real_only'];end if;\n  outcome:=case when cardinality(gates)=0 then 'approved' else 'publication_failed' end;\n  pub:=jsonb_build_object('schema_revision_before','relation@none','gate_failures',to_jsonb(gates),'applied_claim_count',0);\n  update ontology.nexloop_candidate_definitions set status_reason=case when cardinality(gates)=0 then 'awaiting_schema_proposal'\n   else left('publication_failed: '||array_to_string(gates,', '),500) end,updated_at=now_ts\n   where tenant_id=t and world=p_world and candidate_id=x.candidate_id;"
        ]
    ],
    "authz.nexloop_evo_candidate_propose": [
        [
            "'add_vocabulary_value','add_object_type'",
            "'add_vocabulary_value','add_object_type','add_relation_type'"
        ],
        [
            " if exists(select 1 from unnest(v_scope) s where s!~'^(eios:object_type:",
            " if p->>'change_kind'='add_relation_type' then\n  if c->>'dimension' is distinct from 'ontology_schema' or cardinality(v_scope)<>1\n   or coalesce(v_scope[1],'')!~'^eios:relation_type:[a-z][a-z0-9_]{0,63}$'\n   or p->'target_refs' is distinct from to_jsonb(v_scope) then\n   raise exception 'evolution patch invalid: relation scope' using errcode='22023';end if;\n  if not exists(select 1 from ontology.nexloop_candidate_definitions cd\n   where cd.tenant_id=v_tenant and cd.world='real' and cd.kind='relation_type' and cd.status='pending_review'\n    and 'eios:relation_type:'||(cd.candidate->'proposed'->>'name')=v_scope[1]\n    and p->'term_hashes'=jsonb_build_array(encode(sha256(convert_to(runtime.nexloop_canonical_json(\n     (cd.candidate->'proposed')-'display_name'-'name'),'UTF8')),'hex'))\n    and ontology.nexloop_relation_candidate_gates(v_tenant,cd,cd.candidate->'proposed'->>'name',\n     (cd.candidate->'proposed')-'display_name'-'name',true)='{}'::text[]) then\n   raise exception 'relation review required' using errcode='42501';end if;\n else\n if exists(select 1 from unnest(v_scope) s where s!~'^(eios:object_type:"
        ],
        [
            " -- AT-048:",
            " end if;\n -- AT-048:"
        ]
    ],
    "authz.nexloop_schema_proposal_freeze": [
        [
            "'add_vocabulary_value','add_object_type'",
            "'add_vocabulary_value','add_object_type','add_relation_type'"
        ],
        [
            "v_target:=case when v_op='add_object_type'",
            "v_target:=case when v_op='add_relation_type' then 'eios:relation_type:'||v_type when v_op='add_object_type'"
        ],
        [
            " if v_op='add_object_type' then",
            " if v_op='add_relation_type' then\n  if x.allowed_change_scope is distinct from array[v_target] or cardinality(v_definitions)<>1\n   or not exists(select 1 from runtime.nexloop_evo_patches ep where ep.tenant_id=v_tenant and ep.world='real'\n    and ep.patch_id=x.patch_id and ep.body->>'change_kind'=v_op and ep.body->'term_hashes'=\n     jsonb_build_array(encode(sha256(convert_to(runtime.nexloop_canonical_json(b->'change'),'UTF8')),'hex')))\n   or not exists(select 1 from ontology.nexloop_candidate_definitions cd where cd.tenant_id=v_tenant and cd.world='real'\n    and cd.candidate_id=v_definitions[1] and ontology.nexloop_relation_candidate_gates(v_tenant,cd,v_type,b->'change',true)='{}'::text[]) then\n   raise exception 'relation proposal requires matching approval and patch' using errcode='42501';end if;\n  v_version:=0;v_parent:=encode(sha256(convert_to('nexloop:schema-parent:none:'||v_target,'UTF8')),'hex');\n elsif v_op='add_object_type' then"
        ]
    ],
    "authz.nexloop_read_schema_publication_basis": [
        [
            " select d.version,d.definition into v,s",
            " if r.operation='add_relation_type' then\n  return jsonb_build_object('proposal_id',r.proposal_id,'status',r.status,'operation',r.operation,'type_name',r.type_name,'change',r.change,\n   'parent_schema_version',0,'latest_version',null,'schema',null,'actions','[]'::jsonb,'object_count',0,\n   'relation_names',array(select r.type_name from ontology.relation_type_versions d where d.tenant_id=t\n    and array[d.relation_name,d.definition->>'inverse_name'] && array[r.type_name,r.change->>'inverse_name'] limit 1),\n   'endpoint_types',array(select distinct type_name from ontology.object_type_versions where tenant_id=t\n    and type_name in (r.change->>'source_type',r.change->>'target_type') order by type_name));\n end if;\n select d.version,d.definition into v,s"
        ]
    ],
    "ontology.nexloop_schema_publication_gates": [
        [
            "g text[]:=ontology.nexloop_schema_publication_gates_before_publish_gate(p_tenant,r,p_kind,p_pub,p_hide);v jsonb;",
            "g text[];v jsonb;cd ontology.nexloop_candidate_definitions;"
        ],
        [
            " if cardinality(g)>0 then return g;",
            " if r.operation='add_relation_type' then\n  if p_kind is distinct from 'publish' or p_pub is distinct from jsonb_build_object('actions','[]'::jsonb,'schema',\n   r.change||jsonb_build_object('relation_name',r.type_name,'version',1,'description','','properties','[]'::jsonb,'origin','tenant_review'))\n   then return array['schema_not_the_proposal'];end if;\n  select * into cd from ontology.nexloop_candidate_definitions where tenant_id=p_tenant and world='real'\n    and candidate_id=r.candidate_definition_ids[1] and cardinality(r.candidate_definition_ids)=1;\n  if not found then return array['approval_missing'];end if;\n  g:=ontology.nexloop_relation_candidate_gates(p_tenant,cd,r.type_name,r.change,true);\n else\n  g:=ontology.nexloop_schema_publication_gates_before_publish_gate(p_tenant,r,p_kind,p_pub,p_hide);\n end if;\n if cardinality(g)>0 then return g;"
        ]
    ],
    "authz.nexloop_schema_proposal_publish": [
        [
            " gates:=ontology.nexloop_schema_publication_gates",
            " if r.operation='add_relation_type' then\n  perform 1 from ontology.nexloop_candidate_definitions where tenant_id=t and world='real' and candidate_id=r.candidate_definition_ids[1] for update;\n  perform pg_advisory_xact_lock(hashtextextended('relation-types:'||t,0));\n end if;\n gates:=ontology.nexloop_schema_publication_gates"
        ],
        [
            " insert into ontology.object_type_versions(tenant_id,type_name,version,definition)",
            " if r.operation='add_relation_type' then\n  oldv:=null;\n  insert into ontology.relation_type_versions(tenant_id,relation_name,version,definition) values(t,r.type_name,1,pub->'schema');\n  perform ontology.nexloop_candidate_transition(t,p_world,cd.candidate_id,cd.revision,'pending_review','published','human',\n   'human:'||principal,'schema published',jsonb_build_object('proposal_id',r.proposal_id))\n   from ontology.nexloop_candidate_definitions cd where cd.tenant_id=t and cd.world=p_world and cd.candidate_id=r.candidate_definition_ids[1];\n else\n insert into ontology.object_type_versions(tenant_id,type_name,version,definition)"
        ],
        [
            " for act in select value",
            " end if;\n for act in select value"
        ]
    ]
}
