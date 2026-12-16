"""NX-020 background matching: claim-match feed → ClaimMatcher → CandidateGluer.

Recording Claims (the end of an extraction run) marks their Conversation in the same
transaction (0092). This worker (nexloop_domain_worker service, claim_matcher principal)
matches every Claim of the Conversation, applies the resulting proposals through the
governed edit/create Actions (proposal state machine, revision conflict → reassess), then
glues newly staged candidate definitions (NX-045). Matching is idempotent per
(Claim, matcher version), so a replayed or re-marked Conversation never duplicates
proposals or candidates.
"""
import logging
import time

from eios.authz import facts as F
from eios.authz.errors import AuthorizationUnavailable
from nexloop_eios.authorization import authority_request_scoped
from nexloop_eios.candidate_merge import MergeConfigurationMissing
from nexloop_eios.claim_matching import EditActionStale,MatchProviderUnavailable,MatchRejected
from nexloop_eios.review_actions import ReviewReflowWorker
from nexloop_eios.structured_log import failure_detail
from nexloop_eios.work_feed import WorkFeed,WorkFeedDenied,retry_delay

FEED='claim-match'
log=logging.getLogger(__name__)
# Missing merge configuration: one log line per interval per process (the worker object is rebuilt every tick).
MISSING_LOG_SECONDS=600
# Between a Schema publication and the claim-match.json rebinding (EditActionStale): later, not a failure (0401 defer, no attempt
# spent); past a week the feed answers defer_limit and the item falls back to a counted retry.
STALE_DEFER_SECONDS=60
STALE_MAX_DEFER_SECONDS=7*24*3600
_missing_logged_at=None
REFLOW_INTERVAL_SECONDS=60
_reflow_started_at=None


def _reflow_due():
    global _reflow_started_at
    now=time.monotonic()
    if _reflow_started_at is not None and now-_reflow_started_at<REFLOW_INTERVAL_SECONDS:return False
    _reflow_started_at=now
    return True


def _note_missing():
    global _missing_logged_at
    now=time.monotonic()
    if _missing_logged_at is None or now-_missing_logged_at>=MISSING_LOG_SECONDS:
        _missing_logged_at=now
        log.warning('claim-matcher idle %s',{'code':MergeConfigurationMissing.code,'stage':'glue'})


class ClaimMatchWorker:
    def __init__(self,pool,session,signer,*,matcher,gluer=None,batch=10,lease_seconds=300,max_attempts=5,retry_base_seconds=30):
        self.pool,self.session,self.signer=pool,session,signer
        self.feed=WorkFeed(pool,session,signer,feed=FEED)
        self.matcher,self.gluer=matcher,gluer
        self.batch,self.lease_seconds,self.max_attempts,self.retry_base_seconds=batch,lease_seconds,max_attempts,retry_base_seconds

    def _settled(self,item):
        """0148: nothing in this leased item's Conversation is left to match (e.g. the commitment keeper resolved its Claims first);
        a boolean only. Without this the purpose READ had already ended and every attempt was denied until the item dead-lettered.
        A matcher without the purpose rule (configured grants on the exact objects) gets no answer and matches as before."""
        import psycopg
        from nexloop_eios.assembly import verify_application_role
        try:
            with self.pool.connection() as db:
                verify_application_role(db)
                return db.execute('select authz.nexloop_claim_match_settled(%s,%s,%s,%s)',
                    (self.session.token_digest,self.session.world,item['item_key'],item['fence'])).fetchone()[0] is True
        except psycopg.errors.InsufficientPrivilege:return False

    @authority_request_scoped
    def run_once(self):
        summary={'conversations':0,'matched':0,'applied':0,'glued':0,'changed':0,'retry':0,'dead_lettered':0,'lease_lost':0,'settled':0}
        for item in self.feed.claim(limit=self.batch,lease_seconds=self.lease_seconds):
            try:
                if self._settled(item):
                    status=self.feed.complete(item_key=item['item_key'],fence=item['fence'])
                    summary['settled' if status=='completed' else status]+=1;continue
                result=self.matcher.process_conversation(item['payload']['conversation_id'])
                if any(s==EditActionStale.code for s in result['applied'].values()):raise EditActionStale('proposal waits for the edit Action')
            except WorkFeedDenied:raise
            except EditActionStale:
                status=self.feed.defer(item_key=item['item_key'],fence=item['fence'],code=EditActionStale.code,
                    delay_seconds=STALE_DEFER_SECONDS,max_defer_seconds=STALE_MAX_DEFER_SECONDS)
                if status=='defer_limit':
                    status=self.feed.retry(item_key=item['item_key'],fence=item['fence'],code=EditActionStale.code,
                        delay_seconds=retry_delay(item['attempts'],self.retry_base_seconds),max_attempts=self.max_attempts)
                key={'deferred':'deferred','pending':'retry'}.get(status,status);summary[key]=summary.get(key,0)+1;continue
            except Exception as error:
                code=('provider_unavailable' if isinstance(error,MatchProviderUnavailable) else 'output_rejected' if isinstance(error,MatchRejected)
                    else 'denied' if isinstance(error,(PermissionError,F.AuthorizationFactDenied,AuthorizationUnavailable)) else 'match_failed')
                status=self.feed.retry(item_key=item['item_key'],fence=item['fence'],code=code,
                    delay_seconds=retry_delay(item['attempts'],self.retry_base_seconds),max_attempts=self.max_attempts)
                summary['retry' if status=='pending' else status]+=1;continue
            summary['matched']+=len(result['matches']);summary['applied']+=sum(1 for s in result['applied'].values() if s=='applied')
            status=self.feed.complete(item_key=item['item_key'],fence=item['fence'])
            summary['conversations' if status=='completed' else status]+=1
        if self.gluer is not None:
            # Staged candidates without an active merge configuration: an explicit idle state (alert rule
            # candidates_without_merge_configuration, merge_configuration --doctor), not a failed tick every 2 s.
            try:summary['glued']=len(self.gluer.process_staged())
            except MergeConfigurationMissing:
                summary['glue']=MergeConfigurationMissing.code;_note_missing()
            if _reflow_due():
                try:
                    results=ReviewReflowWorker(self.pool,self.session,self.signer,gluer=self.gluer).run_pending()
                    summary['reflow']={state:sum(r['status']==state for r in results.values()) for state in ('done','waiting')}
                except Exception as error:
                    log.warning('claim-matcher reflow failed %s',{**failure_detail(error),'stage':'reflow'})
                    summary['reflow']='failed'
        return summary
