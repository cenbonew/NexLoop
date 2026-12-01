"""ADR-047 §2.1 on PostgreSQL: after a real human NX-040 F3 publication (browser session, F3 transaction), the workbench roles read the
tenant's Action lineage through the technical configurator and the declared Action's successor joins the role that holds it - named by
the publication alone, nothing written by the read. Consumer.edit is put on the closed list for this test only: the fixture's
publication creates exactly that successor (the shipped list holds Actions this fixture tenant does not publish)."""
import copy

import pytest

from nexloop_eios import service_grants as G
from nexloop_eios import workbench_roles as W
from test_browser_identity_reads import identity  # noqa: F401
from test_browser_session_creation import uow  # noqa: F401
from test_claim_matching_pg import env  # noqa: F401
from test_grants_follow_schema_publication_pg import EDIT2, configurator, published
from test_review_decisions_pg import TENANT, review  # noqa: F401
from test_workbench_roles_follow import ROLES

pytestmark = pytest.mark.parametrize('env', [TENANT], indirect=True)
EDIT1 = 'eios:action:Consumer.edit:1'


def test_a_human_publication_moves_the_declared_workbench_grant_to_the_successor(review, monkeypatch):  # noqa: F811
    f = review
    roles = copy.deepcopy(ROLES)
    roles['roles']['operator'].append(EDIT1)
    monkeypatch.setattr(W, 'WORKBENCH_FOLLOWABLE', W.WORKBENCH_FOLLOWABLE | {EDIT1})
    roles = W.validate_roles({**roles, W.FOLLOW: sorted(roles[W.FOLLOW] + [EDIT1])})
    dsn = configurator(f)
    before = W.followed(roles, dsn, TENANT)
    assert before['roles'] == roles['roles'] and before['manifest_version'] == W.follow_version(roles['manifest_version'], 0)
    publication = published(f)
    lineage = G.action_lineage(dsn, TENANT)
    assert next(r for r in lineage if r['resource_id'] == EDIT2)['schema_publication_id'] == publication
    after = W.followed(roles, dsn, TENANT)
    assert after['roles']['operator'] == roles['roles']['operator'] + [EDIT2]
    assert after['roles']['owner'] == roles['roles']['owner'] and after['roles']['reviewer'] == roles['roles']['reviewer']
    assert after['manifest_version'] == W.follow_version(roles['manifest_version'], 1) > before['manifest_version']
    # Undeclared: the same lineage moves nothing.
    plain = W.validate_roles({**roles, W.FOLLOW: [a for a in roles[W.FOLLOW] if a != EDIT1]})
    assert EDIT2 not in W.followed(plain, dsn, TENANT)['roles']['operator']
