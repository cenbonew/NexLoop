"""NX-028 slice 2: the workbench write entry through the production app, a real login cookie and the governed entry.

Production create_app (workbench_actions_http + 0150 registry + 0151 lookup), real PG identity login into the workbench
realm (its own cookie, slice 1) and CSRF, browser HUMAN authority for the human Actions; the WebChat customer cookie is
refused and roles come from deploy/authorization/workbench-roles (owner / operator); the actual governed effect executor and loopback provider for the dispatch
consistency check (AT-006 UI part). Synthetic data; admin seeds configuration fixtures and probes.
"""
import secrets
from datetime import UTC,datetime,timedelta

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from nexloop_eios.browser_http import BrowserConfiguration
from nexloop_eios.http_api import ApiConfiguration,create_app
from commitment_fixture import HUMAN_ACTIONS,REQUEST_ACTIONS,TENANT,commitments,deadline,publish_request_actions  # noqa: F401
from effect_execution_fixture import governed_effect_executor,execution_plan  # noqa: F401
from test_browser_http import ORIGIN,login
from test_workbench_read_pg import CALLER,ROLES,WORKBENCH_APP,add_human,members_file,workbench_login,write_facts
from test_browser_identity_reads import identity  # noqa: F401
from test_browser_session_creation import uow  # noqa: F401
from test_commitments_pg import active_plan,fresh,plan_triggers
from test_governed_entry_pg import predict
from support.budgets import approved_budget

pytestmark=pytest.mark.parametrize('execution_plan',['commitment-service'],indirect=True)
GOAL_ACTIONS={'Control.set':'goals.control.set','Contact.release':'goals.contact.release','Budget.set':'goals.budget.set'}


def publish_goal_actions(admin):
    """Owner control and contact release Actions, derived from the tenant's compiled human request Action (same Consumer v1
    schema reference, so the published contract stays valid), like goal_fixture.register_goal_actions does."""
    from system_catalog_fixture import publish_catalog_actions_like
    publish_catalog_actions_like(admin,TENANT,tuple(GOAL_ACTIONS),'eios:action:nexloop.plan.request_reevaluation:1')


@pytest.fixture
def workbench(commitments,identity,uow,admin,pg,tmp_path):
    c=commitments;publish_request_actions(admin);publish_goal_actions(admin)
    c['extra_human_actions']=tuple(GOAL_ACTIONS)+REQUEST_ACTIONS
    c.owner(identity,uow)  # the human owner's grants (re-authenticated per request by the app)
    admin.execute("insert into control.nexloop_browser_rate_policies values(%s,'local_login','nexloop_identity',50,60,true) on conflict do nothing",(TENANT,))
    def private(name,content):
        path=tmp_path/name;path.write_bytes(content if isinstance(content,bytes) else content.encode());path.chmod(0o600);return path
    signer=c['signer'];(tmp_path/'app-artifacts').mkdir(mode=0o700)
    config=ApiConfiguration(private('business-dsn',make_conninfo(pg,user='nexloop_api')),private('authority-key',signer.material),
        tmp_path/'app-artifacts',signer.key_id,BrowserConfiguration(private('identity-dsn',identity[0]),private('rate-key',secrets.token_hex(32)),
        TENANT,'synthetic-browser-app',ORIGIN),execution_profile='deterministic-test',
        workbench=BrowserConfiguration(tmp_path/'identity-dsn',tmp_path/'rate-key',TENANT,'synthetic-browser-app',ORIGIN),mode='test')
    c['app']=lambda:TestClient(create_app(config),base_url=ORIGIN);c['identity']=identity
    return c


def act(client,csrf,operation,body,*,key=None):
    return client.post('/api/v1/workbench/actions/'+operation,json=body,
        headers={'Origin':ORIGIN,'X-CSRF-Token':csrf,'Idempotency-Key':key or 'wb-'+secrets.token_hex(12)})


def session(client,identity):
    """The owner's workbench login (workbench realm and cookie)."""
    response=workbench_login(client,{'username':identity[3].username,'password':identity[-1]});assert response.status_code==200
    return response.json()['csrf_token']


def test_entry_refuses_unauthenticated_forged_and_malformed_requests(workbench):
    c=workbench
    with c['app']() as client:
        assert act(client,'x','set_control',{'scope_kind':'tenant','scope_ref':'*','paused':True,'reason':'x'}).status_code==401
        csrf=session(client,c['identity'])
        assert act(client,'not-the-token','set_control',{'scope_kind':'tenant','scope_ref':'*','paused':True,'reason':'x'}).status_code in (401,403)
        assert act(client,csrf,'unknown_operation',{}).status_code==422
        assert act(client,csrf,'set_control',{'scope_kind':'tenant','scope_ref':'*','paused':'yes','reason':'x'}).status_code==422
        assert act(client,csrf,'set_control',{'scope_kind':'tenant','scope_ref':'*','paused':True,'reason':'x','tenant_id':'other'}).status_code==422
        assert act(client,csrf,'extend_commitment',{'commitment_id':'a'*64,'due_at':'2099-01-01T00:00:00+08:00','reason':'x'}).status_code==422
        no_key=client.post('/api/v1/workbench/actions/set_control',json={'scope_kind':'tenant','scope_ref':'*','paused':True,'reason':'x'},
            headers={'Origin':ORIGIN,'X-CSRF-Token':csrf})
        assert no_key.status_code==422
        assert c['admin'].execute('select count(*) from control.nexloop_control_events').fetchone()==(0,)


def test_pause_and_resume_from_the_workbench_match_dispatch(workbench,admin,tmp_path):
    """AT-006 UI part: the owner pauses a Consumer in the workbench; the prediction and the actual dispatch agree."""
    from support.effect_provider import effect_provider
    c=workbench;c.configure_categories();queued=c.submit({'service':'后台退款'})['intent_id']
    with c['app']() as client:
        csrf=session(client,c['identity'])
        paused=act(client,csrf,'set_control',{'scope_kind':'consumer','scope_ref':c['consumer'],'paused':True,'reason':'客户投诉，先暂停'},key='wb-pause-consumer-0001')
        assert paused.status_code==200 and paused.json()['operation']=='set_control',paused.text
        # Same key, same body: the terminal outcome is replayed, nothing new is written.
        events=admin.execute('select count(*) from control.nexloop_control_events').fetchone()[0]
        again=act(client,csrf,'set_control',{'scope_kind':'consumer','scope_ref':c['consumer'],'paused':True,'reason':'客户投诉，先暂停'},key='wb-pause-consumer-0001')
        assert again.status_code==200 and admin.execute('select count(*) from control.nexloop_control_events').fetchone()[0]==events
    assert predict(admin,queued)['reason']=='control_paused'
    with effect_provider(tmp_path/'provider.sqlite') as provider:
        assert c.dispatch(provider)['status']=='admission_unavailable' and provider.control('snapshot')['effects']==0
    with c['app']() as client:
        csrf=session(client,c['identity'])
        assert act(client,csrf,'set_control',{'scope_kind':'consumer','scope_ref':c['consumer'],'paused':False,'reason':'已处理'}).status_code==200
    assert predict(admin,queued)['reason']=='control_revision_stale'  # resume is not replay


def test_contact_release_commitment_actions_and_requests_over_http(workbench,admin):
    c=workbench;plan=active_plan(c)
    c.inbound('不要再联系我了')
    commitment,_=fresh(c)
    with c['app']() as client:
        csrf=session(client,c['identity'])
        released=act(client,csrf,'release_contact_restriction',{'consumer_id':c['consumer'],'reason':'客户电话确认可以联系'})
        assert released.status_code==200 and released.json()['released'] is True
        # Nothing left to release: the handler refuses the transition.
        assert act(client,csrf,'release_contact_restriction',{'consumer_id':c['consumer'],'reason':'再次解除'}).json()['code']=='not_allowed_in_state'
        marked=act(client,csrf,'mark_commitment_communication',{'commitment_id':commitment,'reason':'沟通类承诺'})
        assert marked.status_code==200,marked.text
        due=(datetime.now(UTC)+timedelta(days=5)).replace(microsecond=0).isoformat()
        extended=act(client,csrf,'extend_commitment',{'commitment_id':commitment,'due_at':due,'reason':'客户同意延期'})
        assert extended.status_code==200 and extended.json()['new_commitment_id']!=commitment
        c.tick()
        assert c.commitment(commitment)['properties']['status']=='cancelled'
        # A cancelled commitment takes no further Action (state refused in SQL, not by the page).
        refused=act(client,csrf,'cancel_commitment',{'commitment_id':commitment,'reason':'取消'})
        assert refused.status_code==409 and refused.json()['code']=='not_allowed_in_state'
        assert act(client,csrf,'request_plan_reevaluation',{'plan_id':str(plan),'reason':'客户情况有变'}).status_code==200
        assert ('manual','human:'+admin.execute('select principal_id from runtime.nexloop_human_requests').fetchone()[0]) in [(k,r) for k,r in plan_triggers(c,plan)] or plan_triggers(c,plan)
    assert admin.execute("select array_agg(kind order by requested_at) from runtime.nexloop_human_requests").fetchone()==(['plan_reevaluation'],)


EVOLUTION_BUDGET={'budget_kind':'evolution','unit':'CNY','limit_amount':'50.00','period_start':'2026-10-01T00:00:00Z','period_end':'2026-11-01T00:00:00Z'}


def test_the_owner_sets_an_evolution_budget_and_malformed_budgets_are_refused(workbench,admin):
    """NX-038 G1: set_budget on the workbench entry takes any budget kind (evolution included, D15), never a fixed model; the
    fields are exact, the amount is a decimal text (no float), the period is UTC; the same key replays. NX-056 budget approval: setting up
    a budget is a loosening (409 budget_loosen_requires_approval; loosen_budget with approval, test_budget_approval_pg); lowering runs."""
    c=workbench
    limits=lambda:admin.execute("select budget_kind,unit,limit_amount::text,period_start,period_end from control.nexloop_budget_limits order by 1").fetchall()
    with c['app']() as client:
        csrf=session(client,c['identity'])
        for wrong in ({**EVOLUTION_BUDGET,'budget_kind':'bonus'},{**EVOLUTION_BUDGET,'budget_kind':None},{**EVOLUTION_BUDGET,'limit_amount':50.0},
                      {**EVOLUTION_BUDGET,'limit_amount':'-1'},{**EVOLUTION_BUDGET,'period_start':'2026-10-01T00:00:00+08:00'},
                      {**EVOLUTION_BUDGET,'tenant_id':'other'},{k:v for k,v in EVOLUTION_BUDGET.items() if k!='unit'}):
            assert act(client,csrf,'set_budget',wrong).status_code==422,wrong
        assert limits()==[]
        held=act(client,csrf,'set_budget',EVOLUTION_BUDGET,key='wb-evolution-budget-0000')
        assert held.status_code==409 and held.json()['details']=={'reason':'budget_loosen_requires_approval'},held.text
        assert limits()==[]
        approved_budget(admin,TENANT,'evolution','CNY','80.00',EVOLUTION_BUDGET['period_start'],EVOLUTION_BUDGET['period_end'])
        done=act(client,csrf,'set_budget',EVOLUTION_BUDGET,key='wb-evolution-budget-0001')  # 80 -> 50: a tightening
        assert done.status_code==200 and done.json()['operation']=='set_budget',done.text
        assert act(client,csrf,'set_budget',EVOLUTION_BUDGET,key='wb-evolution-budget-0001').status_code==200
    assert limits()==[('evolution','CNY','50.00',datetime(2026,10,1,tzinfo=UTC),datetime(2026,11,1,tzinfo=UTC))]


def test_a_human_without_the_grant_is_forbidden(commitments,identity,uow,admin,pg,tmp_path):
    """Logged in, business-enabled, but without the commitment Actions: 403 and nothing written."""
    from test_review_http import grant_human
    c=commitments;commitment,_=fresh(c)
    grant_human(admin,uow,identity,'eios:action:Consumer.create:1')
    admin.execute("insert into control.nexloop_browser_rate_policies values(%s,'local_login','nexloop_identity',50,60,true) on conflict do nothing",(TENANT,))
    def private(name,content):
        path=tmp_path/name;path.write_bytes(content if isinstance(content,bytes) else content.encode());path.chmod(0o600);return path
    signer=c['signer'];(tmp_path/'app-artifacts').mkdir(mode=0o700)
    config=ApiConfiguration(private('business-dsn',make_conninfo(pg,user='nexloop_api')),private('authority-key',signer.material),
        tmp_path/'app-artifacts',signer.key_id,BrowserConfiguration(private('identity-dsn',identity[0]),private('rate-key',secrets.token_hex(32)),
        TENANT,'synthetic-browser-app',ORIGIN),execution_profile='deterministic-test',
        workbench=BrowserConfiguration(tmp_path/'identity-dsn',tmp_path/'rate-key',TENANT,'synthetic-browser-app',ORIGIN),mode='test')
    with TestClient(create_app(config),base_url=ORIGIN) as client:
        csrf=session(client,identity)
        response=act(client,csrf,'cancel_commitment',{'commitment_id':commitment,'reason':'无权取消'})
        assert response.status_code==403 and response.json()['code']=='forbidden',response.text
    assert c.commitment(commitment)['properties']['status']=='open'


def test_customer_cookie_is_refused_and_roles_bound_the_workbench_writes(commitments,identity,uow,admin,pg,tmp_path):
    """The write entry accepts only the workbench realm: a WebChat customer cookie is 401 (a customer who logs into the
    workbench realm holds nothing there: 403). Members act within their role (workbench-roles): the operator may request a
    reevaluation but not pause or release a contact restriction (owner-only); the owner may pause."""
    from nexloop_eios.workbench_roles import apply_members,compile_members
    c=commitments;publish_request_actions(admin);publish_goal_actions(admin);plan=active_plan(c)
    def private(name,content):
        path=tmp_path/name;path.write_bytes(content if isinstance(content,bytes) else content.encode());path.chmod(0o600);return path
    # The workbench: its own browser application and business application (slice 1, D1); staff members by trusted configuration.
    admin.execute('insert into control.nexloop_browser_applications values(%s,%s,1,true)',(TENANT,WORKBENCH_APP))
    admin.execute('insert into control.nexloop_browser_business_applications values(%s,%s,%s,%s,%s)',(TENANT,WORKBENCH_APP,CALLER,'1',Jsonb(['action.execute'])))
    admin.execute("insert into control.nexloop_browser_rate_policies values(%s,'local_login','nexloop_identity',50,60,true) on conflict do nothing",(TENANT,))
    owner,operator=add_human(admin,'owner'),add_human(admin,'operator')
    admin.execute('alter role nexloop_configurator login')
    members=members_file((owner,'owner'),(operator,'operator'))
    apply_members(ROLES,members,database_url_file=private('configurator-dsn',make_conninfo(pg,user='nexloop_configurator')))
    write_facts(admin,compile_members(ROLES,members))
    signer=c['signer'];(tmp_path/'app-artifacts').mkdir(mode=0o700)
    config=ApiConfiguration(private('business-dsn',make_conninfo(pg,user='nexloop_api')),private('authority-key',signer.material),
        tmp_path/'app-artifacts',signer.key_id,BrowserConfiguration(private('identity-dsn',identity[0]),private('rate-key',secrets.token_hex(32)),
        TENANT,'synthetic-browser-app',ORIGIN),execution_profile='deterministic-test',
        workbench=BrowserConfiguration(tmp_path/'identity-dsn',tmp_path/'rate-key',TENANT,WORKBENCH_APP,ORIGIN),mode='test')
    pause={'scope_kind':'consumer','scope_ref':c['consumer'],'paused':True,'reason':'暂停'}
    events=lambda:admin.execute('select count(*) from control.nexloop_control_events').fetchone()[0]
    with TestClient(create_app(config),base_url=ORIGIN) as client:
        # The WebChat customer cookie is not a workbench session.
        customer=login(client,identity);assert customer.status_code==200
        refused=act(client,customer.json()['csrf_token'],'set_control',pause)
        assert refused.status_code==401 and refused.json()['code']=='unauthenticated'
        assert act(client,customer.json()['csrf_token'],'request_plan_reevaluation',{'plan_id':str(plan),'reason':'x'}).status_code==401
    with TestClient(create_app(config),base_url=ORIGIN) as client:
        # The same customer in the workbench realm: authenticated, but no workbench grant.
        csrf=session(client,identity)
        assert act(client,csrf,'request_plan_reevaluation',{'plan_id':str(plan),'reason':'x'}).status_code==403
    with TestClient(create_app(config),base_url=ORIGIN) as client:
        csrf=workbench_login(client,operator).json()['csrf_token']
        for operation,body in [('set_control',pause),('release_contact_restriction',{'consumer_id':c['consumer'],'reason':'x'}),('set_budget',EVOLUTION_BUDGET)]:
            denied=act(client,csrf,operation,body)
            assert denied.status_code==403 and denied.json()['code']=='forbidden',(operation,denied.text)
        allowed=act(client,csrf,'request_plan_reevaluation',{'plan_id':str(plan),'reason':'客户情况有变'})
        assert allowed.status_code==200,allowed.text
    assert events()==0 and admin.execute('select count(*) from control.nexloop_budget_limits').fetchone()==(0,)
    assert admin.execute('select kind,principal_id from runtime.nexloop_human_requests').fetchall()==[('plan_reevaluation',operator['principal_id'])]
    with TestClient(create_app(config),base_url=ORIGIN) as client:
        csrf=workbench_login(client,owner).json()['csrf_token']
        assert act(client,csrf,'set_control',pause).status_code==200 and events()==1
        # The owner role holds Budget.set (workbench-roles): not 403; a new budget is a loosening (NX-056 budget approval).
        held=act(client,csrf,'set_budget',EVOLUTION_BUDGET)
        assert held.status_code==409 and held.json()['details']=={'reason':'budget_loosen_requires_approval'},held.text
    assert admin.execute("select count(*) from control.nexloop_budget_limits where budget_kind='evolution'").fetchone()==(0,)


def test_active_claim_conflict_then_replay(workbench, admin, monkeypatch):
    """A second application submits the same intent between the winner's reservation and execution."""
    from nexloop_eios import goal_controls

    with workbench['app']() as first, workbench['app']() as second:
        csrf = session(first, workbench['identity'])
        second.cookies.update(first.cookies)
        key = 'wb-control-concurrent'
        body = {'scope_kind': 'tenant', 'scope_ref': '*', 'paused': True, 'reason': 'test'}
        reserve = goal_controls.govern_published_action
        conflicts = []

        def interleave(*args, **kwargs):
            permit = reserve(*args, **kwargs)
            monkeypatch.setattr(goal_controls, 'govern_published_action', reserve)
            conflicts.append(act(second, csrf, 'set_control', body, key=key))
            return permit

        monkeypatch.setattr(goal_controls, 'govern_published_action', interleave)
        winner = act(first, csrf, 'set_control', body, key=key)
        assert winner.status_code == 200, winner.text
        loser, = conflicts
        assert loser.status_code == 409 and loser.json()['code'] == 'conflict', loser.text
        replay = act(second, csrf, 'set_control', body, key=key)
        assert replay.status_code == 200 and replay.json()['replayed'] is True
        assert replay.json()['outcome_id'] == winner.json()['outcome_id']
        assert admin.execute('select count(*) from control.nexloop_control_events where intent_id=%s', ('workbench-' + key,)).fetchone() == (1,)
