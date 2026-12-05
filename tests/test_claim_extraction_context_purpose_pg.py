"""A leased worker reads accepted extraction context through its manifest purpose rule."""
from nexloop_eios.claim_extraction_jobs import QUEUE, SOURCE
from nexloop_eios.durable_queue import PostgresDurableQueue
from nexloop_eios.message_read import message_read_basis
from nexloop_eios.object_reads import AuthorizedObjectReader
from test_message_purpose_reads_pg import (
    browser_business, conversations, deployed, identity, published_action, uow,  # noqa: F401
    grant_count, read, refused,
)


def test_context_read_requires_list_membership_conversation_and_live_lease(deployed, admin):
    context, window, unlisted = deployed['ids']
    foreign = deployed['other_ids'][0]
    principal = deployed['principal']('claim_extraction_worker')
    assert grant_count(admin, principal) == 0

    # Include the foreign ID deliberately. Only this conversation has a queued job.
    pool, scheduler = deployed['session']('claim_extraction_scheduler')
    producer = PostgresDurableQueue(pool, scheduler, deployed['signer'], queue=QUEUE)
    accepted = producer.accept(source_id=SOURCE, event_id='context-purpose-window', payload={
        'conversation_id': deployed['conversation_id'], 'through_sequence': 2,
        'message_ids': [window], 'context_message_ids': [context, foreign],
    })
    pool, worker = deployed['session']('claim_extraction_worker')
    queue = PostgresDurableQueue(pool, worker, deployed['signer'], queue=QUEUE)
    item = queue.claim(lease_seconds=120)
    assert item['task_id'] == accepted['task_id']
    reader = AuthorizedObjectReader(pool, worker, deployed['signer'])
    for message, body in ((window, '解决后我再考虑续费。'), (context, '付款页面一直报错。')):
        basis = message_read_basis(pool, worker, message)
        assert (basis['mode'], basis['purpose'], basis['job_id']) == ('purpose', 'claim_extraction', item['task_id'])
        assert read(reader, 'Message', message, ('body',)) == {'body': body}
    refused(reader, 'Message', unlisted, ('body',))
    refused(reader, 'Message', foreign, ('body',))

    queue.finish(task_id=item['task_id'], fence=item['fence'], status='succeeded', result={'code': 'synthetic'})
    refused(reader, 'Message', context, ('body',))
