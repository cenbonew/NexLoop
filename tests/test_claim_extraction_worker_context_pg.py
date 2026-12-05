"""Purpose-only extraction of a new consumer message after a delivered Agent reply."""
import json

from psycopg.conninfo import make_conninfo

from nexloop_eios.assembly import open_core
from nexloop_eios.authorization import authenticate_service
from nexloop_eios.claim_extraction_jobs import QUEUE, SOURCE, ClaimExtractionWorker
from nexloop_eios.durable_queue import PostgresDurableQueue
from load_template import apply_service_grants
from local_message_assembly_fixture import assembled_message, business_plan, configured  # noqa: F401
from test_extraction_dedupe_pg import Scripted, answer, claim
from test_message_purpose_reads_pg import grant_count
from test_outbound_messages_pg import chain, delivery_material, delivery_service, effect_worker


def test_worker_records_only_the_new_consumer_message_after_an_agent_reply(assembled_message, admin, pg, tmp_path):
    with chain(assembled_message, admin, tmp_path, body='请问可以修改联系方式吗？') as chat:
        material = delivery_material(tmp_path)
        with delivery_service(chat, tmp_path, material):
            assert 'fulfilled' in effect_worker(chat, tmp_path, material['provider_config'], material['secret'])
        recorder = chat['recorder']
        created, = recorder.run_once()
        reply = created['message']
        first = chat['consumer']
        assert (reply['direction'], reply['sender_kind'], reply['trigger_message_id']) == ('outbound', 'agent', first['id'])

        text = '只接收站内消息'
        conversation = chat['conversation_id']
        response = chat['client'].post('/api/v1/conversations/' + conversation + '/messages',
                                       headers={**chat['headers'], 'Idempotency-Key': 'context-purpose-new-message'},
                                       json={'body': text})
        assert response.status_code == 202
        target = response.json()['message']
        assert first['sequence'] < reply['sequence'] < target['sequence']

        private = tmp_path / 'extraction-services'
        private.mkdir(mode=0o700)
        apply_service_grants(admin, pg, private, tenant=chat['tenant'])
        roles = json.loads((private / 'service-principals.json').read_text())
        tokens = json.loads((private / 'service-tokens.json').read_text())

        def session(pool, role):
            return authenticate_service(pool, tokens[roles[role]['credential_reference']], world='real')

        producer = PostgresDurableQueue(recorder.pool, session(recorder.pool, 'claim_extraction_scheduler'), recorder.signer, queue=QUEUE)
        task = producer.accept(source_id=SOURCE, event_id='context-purpose-after-reply', payload={
            'conversation_id': conversation, 'through_sequence': target['sequence'],
            'message_ids': [target['id']], 'context_message_ids': [first['id'], reply['id']],
        })
        seq = target['sequence']
        provider = Scripted('context-purpose', [answer([seq], claim(
            seq, text, 'preference', '联系方式', {'type': 'string', 'value': '站内消息'}))])
        with open_core(make_conninfo(pg, user='nexloop_domain_worker')) as pool:
            worker = session(pool, 'claim_extraction_worker')
            principal = worker.authentication.subject_principal_id
            assert grant_count(admin, principal) == 0
            rules = admin.execute("""select fact_kind, payload->>'purpose' from authz.nexloop_authority_facts
                where tenant_id=%s and entity_key[1]=%s and fact_kind in ('message_read_rule','message_purpose_rule')
                and payload->'active'='true'::jsonb""", (chat['tenant'], principal)).fetchall()
            assert rules == [('message_purpose_rule', 'claim_extraction')]
            outcome = ClaimExtractionWorker(pool, worker, recorder.signer, provider).run_once()

        status, result = admin.execute('select status,result from runtime.jobs where tenant_id=%s and job_id=%s',
                                      (chat['tenant'], task['task_id'])).fetchone()
        assert (outcome, status, result['code']) == ('succeeded', 'succeeded', 'recorded')
        assert provider.calls == 1
        rows = provider.last_payload['conversation_data']
        assert [(r['ref'], r['speaker'], r.get('context', False)) for r in rows] == [
            (first['sequence'], '顾客', True), (reply['sequence'], '客服', True), (seq, '顾客', False)]
        assert rows[1]['reply_to_ref'] == first['sequence']
        sources = admin.execute('select source_message_id from ontology.nexloop_claims where tenant_id=%s and conversation_id=%s',
                                (chat['tenant'], conversation)).fetchall()
        assert len(sources) == result['claims'] >= 1
        assert {source for (source,) in sources} == {target['id']}
