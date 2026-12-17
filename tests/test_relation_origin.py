"""ADR-051 step 1. No tenant Action binding is needed to verify schema identity."""
import json

import pytest
from pydantic import ValidationError

from eios.ontology.models import RelationTypeDefinition
from eios.ontology.semantics import definition_digest, schema_contract_digest, schema_revision
from nexloop_eios.relation_catalog import FIRST_BATCH, definition, manifest, manifest_digest

# c19da26c, in FIRST_BATCH order: name, contract, definition (allow_breaking=False), single-relation revision.
CATALOG_DIGESTS = """
goal_of c4ef34954f8ad7de4a2e3cd9860b42f2a12ab8d4ca426424a10d54a2edb1e95f dba2e6cf120b1fb2a057c92f989a7b13873cb16d2d1093778c82bf1de5cce16f 88c7a584cea476a9
plan_step_of 7b9de0f1778fc106e95d0270e065e8fc5f55a39ac21d91925f24120db6039765 ab5bcc2f6374565038f9304cdfb0e8ffefbf58e10618875071b5138a1794afb5 7254198a39ca1de3
control_of a54d9c854b7db540812410fe06eb930aea388d59b003bd18c44395b3e3077097 1cccf6c3288dc221a5269482f6adb7a4c6dba376c17d03d5868206c57a313023 fe85d93452b1bd63
conversation_of 9cdf6d6ae0dc23e3befdecb12862776997498acdce44b193d59d300f25616584 a6efc83aa4253bcdd9d2865069ae38c424631b59bfed38cbc1a5a6e7c32dc857 a7fd7030ccf26b26
message_in 0173c64f83816593932c8ea9e92569866b8bd72b9f355ec267f294fea73cc13e 4c44d1850712196aa5f6da6ac04e6ea03c841cc304548f16ab9fae6303973f72 4272706959d6bd25
commitment_to ac06f1865c64a4a3096f666c6e32b9c0f7ba53f8915b5e2aaba91cca7569de8e 08f7897d3e0a47587fef09e64551ed379badac01d409ef28ffe469bdfdc6f3aa ea0415dcdddd2a96
commercial_record_of 1f09fc56d70e94d861bb3ec4e72e5cb181215f20d476c00dfdb3ad791d8305b5 15d289e9367bd2d6963289019985176c1bdb6e1f799c7f134b6ead8bb1ee04af 6067106973c894e6
assignment_of fbe79f7ad1fde277be9113c0eee9a45612b7957fbc3f18f620e0ffeb214525dc 3a31d8aebc757cc00fbe617d9f83fa7d7862fd010988ae9331c9d3a4aae3901d 7c81aa41119b4433
owned_by e5231af50950855c501af995acef02d724a461093e8d698fa80a662e53948543 e4eedee67a4ac86bede717b7e83248796a26d4ddb3ac0b3415b0c9fd61ff6510 e0886bb4b038ec23
role_link_of 387a5f0684b66855a42ee61bba83fd532faa8c2254be6f8457db081a149c8c32 ae5a84f571855640116b05eb65ed2311eb64086663922d189dc167333058627c 1e8a0c1328dae12d
service_offering_of 97d1a8a625d10ba424141d284ca73cf6dfce8528e33e4bf68ddac152b842c3df d1d22955511bbc66402dc0885929ca7e4a5eade2d0af0508d11701d2121f0a18 12785b87ea38a81a
incentive_offering_of 7894047b51e4cd835ccce839f38243387aa6f44d3a55a198b8094993864de57a 2b8493a68658f098b00be29ff28a48ca4191103b6047eb126d92dbe58a60d881 b9e3bbfe90a90d43
scope_for_consumer 1bf29ffce018b2d4f88265476a37a671da082d87ba1e05630ba87b2e86c03dd8 d50c3c839339739f25f1edfdebbf303ea68af542c5c70ad9a60101f75415b1f0 9bbda975cb6e0dc4
assessment_evidence d823ae0d519143683839fb857328c92f461faf28d441f2746c26a7389b732329 6fe0e119c8798b2f354d131b95f787bd4a23b108138378cfe96876d1b41a6630 94385e36c7c25801
step_in_goal b22a957e0e1488f4b99bdb4c39177feefc3a0264c1ddae29dcfc983672b916ef 43b050e4dcfba50e1b90ad78594a1d747f6a990459295e83389028848532b36b 7944493a7ecb0e9f
step_under_control f1af65130229106d0019d172564b4b199d26a8981626364fcd3ff8cdb88468c4 f09f7bcca7809897214da5d165d21c6b0c44fa8b8494ed79fa162eccb350c0f6 c1bb046471a62044
commitment_for_goal 67c9644744122600fd57967b814471fcfe88dd36dbd82d538028ce93048f2dc5 d7d27c1c5bdf9c31b0b92ec1bbccdfe3cd0f8baf716609234ef8cb47662582fd a98fad82b2cda265
supersedes ae3c126e64fdb38bacd6a94833d9fdf8e4f05098560e15d8f9491282b7c1bbe3 03b14158e8d3f4984ce1aa3e5ff6ed0edc23cd66403eca54fc5061e7fee8dd9c e673c666a21fa91a
assignment_for_message 51b2b75a13dd5c8943ef063b36e68ca2e5d29f9850619e661f118958aa554b91 a6693e3b52470179998d643a6cd0f064d73237e4b9015e8db3e3c149761b4290 72cd6c93f329e8ee
assignment_goal f00868d9ed00d8ef7c00756484bd2888a8ca10fbd37ec99a3ceede61dbe5c15c 701614e0e8c95a7c92d843ec0d54b1ad71de790adc8effaaebc5b9e1004dee5f e8c932392d6bb024
assignment_step 73127d9e80f5cada6f6ba642925a796c2c28c1f00738ed76f78564143f9a34ba 4609d768934f5e2a2f28f86ae92bc24e060641d87e1e9911999f07273f106cdf f8064d57f5ed2134
assignment_control 81805b21103435caef65a77c762aeefa3abbafe6549af78618128bfa3cfd3885 d2665957c8cf96fe365dcd23c428bfae51df9399cf442d5c78d214dc271c8d8d 9bc797a68f17e01c
role_link_role 52f1a8c741a818474223cc77a508237c19dad7e75086a822f5e2900ca9243fa4 ac8911845fa6303e29966e1b86e8a7f09861e5687f2335d686fe1413198d3a28 95aafa1d54f9e613
service_offering_ref 38beeadfd4a5102cadcea22aeb826cc44824b935dec40e2204ae5675c073880b d266cede3c0c5ac2a8e0e9b5d215c27fd0057e8942f96b5ace44546deb7c897f 28a9f23d2f48ab56
incentive_offering_ref ffd0e4f61e82a54295ca7959dc61c93da1a24e2c1dce67e47ebb1f6cbe766e00 a2594d074a41e7e06431c1dc95306d2a1a478b2961922afd05003f0e086724d0 8a0c60ad22daaa87
scope_of_role fd63ab0d74b148b5254a47d3517879335ea1c1a76416cf2197ea88b9188fa529 7fc2bd061205baa7ff4ee60d7df01f29c320933bc81c89d6a25c790283ded4a3 c5ec83c8f7ab4cad
""".strip().splitlines()


def test_system_relation_identities_are_unchanged():
    relations = [definition(spec) for spec in FIRST_BATCH]
    for relation, row in zip(relations, CATALOG_DIGESTS, strict=True):
        name, contract, digest, revision = row.split()
        assert relation.relation_name == name
        assert 'origin' not in relation.model_dump()
        assert schema_contract_digest(relation) == contract
        assert definition_digest(relation, allow_breaking=False) == digest
        assert schema_revision([], [relation], []) == revision
    assert schema_revision([], relations, []) == 'b2e785fe7a9fce39'
    assert manifest_digest(manifest()) == '72eb7799f9565e3fef07fea00852757b1e3b97a0fa8b773399f61251c96bdf7f'


def test_tenant_relation_round_trip():
    stored = dict(relation_name='works_for', source_type='Consumer', target_type='Enterprise',
                  cardinality='many_to_one', inverse_name='employs', description='', version=1,
                  properties=[], origin='tenant_review')
    relation = RelationTypeDefinition.model_validate_json(json.dumps(stored))
    assert relation.origin == 'tenant_review'
    assert relation.model_dump(mode='json') == stored
    assert json.loads(relation.model_dump_json()) == stored
    assert schema_contract_digest(RelationTypeDefinition.model_validate(stored)) == schema_contract_digest(relation)

    legacy = RelationTypeDefinition.model_validate({k: v for k, v in stored.items() if k != 'origin'})
    assert schema_contract_digest(legacy) != schema_contract_digest(relation)
    assert definition_digest(legacy, allow_breaking=False) != definition_digest(relation, allow_breaking=False)
    assert schema_revision([], [legacy], []) != schema_revision([], [relation], [])


@pytest.mark.parametrize('origin', [None, '', 'unknown'])
def test_invalid_stored_origin_is_rejected(origin):
    with pytest.raises(ValidationError, match='origin'):
        RelationTypeDefinition.model_validate({**definition(FIRST_BATCH[0]).model_dump(mode='json'), 'origin': origin})
