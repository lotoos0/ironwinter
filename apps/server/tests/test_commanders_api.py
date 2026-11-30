from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.commanders.models import Commander, CommanderReward, EquipmentLedger, EquipmentStock
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.military.models import Army
from tests.test_city import admin_command, command, player
from tests.test_commanders_engine import rules
from tests.test_military import setup
from tests.test_m4_progression import advance
from tests.test_battle_reports import body as battle_body
from tests.test_military import recruit


def preview():
    data = load_catalog('research-posts-1').model_dump(exclude_unset=True)
    data['version'] = 'commanders-integration-fixture'
    data['commanders'] = rules().model_dump()
    return Catalog.model_validate(data)


def prepared(operator, *, roster_limit=12):
    if roster_limit == 12:
        return setup(operator, ruleset='commanders-1')
    catalog = preview()
    if roster_limit != 12:
        data = catalog.model_dump(exclude_unset=True)
        data['commanders']['roster_limit'] = roster_limit
        catalog = Catalog.model_validate(data)
    # The real API persists a separate immutable fixture snapshot. No production
    # selector exposes the unfinished commander catalog yet.
    with patch('app.worlds.service.load_catalog', return_value=catalog):
        return setup(operator, ruleset='research-posts-1')


def listing(operator, wid):
    response = operator.get(f'/api/v1/worlds/{wid}/commanders')
    assert response.status_code == 200, response.text
    return response.json()


def acquire(operator, wid, candidate, key=None):
    return command(operator, f'/{wid}/commanders/acquire', {'candidate_id': candidate}, key)


def test_acquisition_cost_receipt_validation_and_owner_only_reads():
    assert catalog_id(load_catalog('research-posts-1')) == 'b9f9724c532e4e982cc9c52c8bcbaf21ee0058f579883b4545a33847782ccc50'
    assert load_catalog('commanders-1').commanders == rules()
    with player(admin=True) as operator, player() as stranger:
        wid, cid = prepared(operator, roster_limit=1)
        before = listing(operator, wid)
        option = min(before['candidates'], key=lambda c: c['credits_milli'])
        key = uuid4()
        hired = acquire(operator, wid, option['id'], key)
        assert hired.status_code == 200, hired.text
        assert acquire(operator, wid, option['id'], key).json() == hired.json()
        assert acquire(operator, wid, option['id']).status_code == 409
        other = next(c for c in before['candidates'] if c['id'] != option['id'])
        assert acquire(operator, wid, other['id']).json()['detail'] == 'commander_roster_full'
        after = listing(operator, wid)
        assert len(after['commanders']) == 1
        assert after['balances']['credits'] == before['balances']['credits'] - option['credits_milli']
        assert next(c for c in after['candidates'] if c['id'] == option['id'])['recruited']
        assert stranger.get(f'/api/v1/worlds/{wid}/commanders').status_code == 404
        assert acquire(stranger, wid, other['id']).status_code == 404
        invalid = command(operator, f'/{wid}/commanders/acquire', {'candidate_id': other['id'], 'credits_milli': 0})
        assert invalid.status_code == 422
        invalid = command(operator, f'/{wid}/commanders/change',
            {'commander_id': option['id'], 'action': 'learn', 'skill': 'warfare_training', 'experience': 9999})
        assert invalid.status_code == 422
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.city_id == cid, Ledger.reason == 'commander_recruitment')) == 1
            saved = db.get(Commander, UUID(option['id']))
            old = (saved.experience, dict(saved.skills), dict(saved.equipment), saved.role)
        for _ in range(3):
            listing(operator, wid)
        with sessions() as db:
            saved = db.get(Commander, UUID(option['id']))
            assert old == (saved.experience, saved.skills, saved.equipment, saved.role)


def test_parallel_hire_and_real_assignment_do_not_duplicate_or_change_deployed_commander():
    with player(admin=True) as operator:
        wid, cid = prepared(operator)
        option = listing(operator, wid)['candidates'][0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: acquire(operator, wid, option['id']), range(2)))
        assert sorted(r.status_code for r in results) == [200, 409]
        with sessions() as db:
            army = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == cid))
            aid = str(army.id)
            assert db.scalar(select(func.count()).select_from(Commander).where(Commander.city_id == cid)) == 1
        base = {'commander_id': option['id']}
        assigned = command(operator, f'/{wid}/commanders/change',
            {**base, 'action': 'assign', 'role': 'army', 'target_id': aid})
        assert assigned.status_code == 200, assigned.text
        view = listing(operator, wid)['commanders'][0]
        assert view['role'] == 'army' and view['target_id'] == aid and view['army_attack_permille'] > 1000
        assert command(operator, f'/{wid}/commanders/change',
            {**base, 'action': 'learn', 'skill': 'warfare_training'}).status_code == 409
        assert command(operator, f'/{wid}/commanders/change',
            {**base, 'action': 'equip', 'item': 'field_rifle'}).status_code == 409
        # Explicit deployed-state fixture; actual expedition effects are the next integration gate.
        with sessions.begin() as db:
            db.get(Army, UUID(aid)).status = 'deployed'
        rejected = command(operator, f'/{wid}/commanders/change', {**base, 'action': 'assign'})
        assert rejected.status_code == 409 and rejected.json()['detail'] == 'commander_army_deployed'
        assert not listing(operator, wid)['commanders'][0]['editable']
        assert command(operator, f'/{wid}/commanders/change',
            {**base, 'action': 'equip', 'item': 'field_rifle'}).json()['detail'] == 'commander_army_deployed'


def test_inactive_world_and_missing_workshop_do_not_allow_item_creation():
    with player(admin=True) as operator:
        old, _ = setup(operator)
        assert operator.get(f'/api/v1/worlds/{old}/commanders').json()['detail'] == 'commanders_not_active'
        assert not operator.get(f'/api/v1/worlds/{old}/city').json()['commanders_available']
        wid, cid = prepared(operator)
        assert operator.get(f'/api/v1/worlds/{wid}/city').json()['commanders_available']
        crafted = command(operator, f'/{wid}/equipment/craft', {'item': 'field_rifle'})
        assert crafted.status_code == 409 and crafted.json()['detail'] == 'commander_workshop_required'
        with sessions() as db:
            assert db.get(City, cid) is not None
            assert db.scalar(select(func.count()).select_from(EquipmentStock).where(EquipmentStock.city_id == cid)) == 0
            assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(EquipmentLedger.city_id == cid)) == 0


def test_normal_workshop_crafting_and_equipment_use_real_costs_and_idempotent_goods():
    with player(admin=True) as operator:
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, cid = prepared(operator)
        for plot, building in [(1, 'command_center'), (3, 'iron_mine'), (4, 'steelworks'),
                               (5, 'power_plant'), (6, 'workshop')]:
            built = command(operator, f'/{wid}/city/construction', {'plot': plot, 'building': building})
            assert built.status_code == 200, built.text
            advance(operator, wid, 1200)
        before = listing(operator, wid)
        assert before['crafting_available']
        option = min(before['candidates'], key=lambda c: c['credits_milli'])
        assert acquire(operator, wid, option['id']).status_code == 200
        before = listing(operator, wid)
        key = uuid4()
        made = command(operator, f'/{wid}/equipment/craft', {'item': 'field_rifle'}, key)
        assert made.status_code == 200, made.text
        assert made.json()['result']['item'] == 'field_rifle'
        assert command(operator, f'/{wid}/equipment/craft', {'item': 'field_rifle'}, key).json() == made.json()
        after = listing(operator, wid)
        assert after['inventory'] == {'field_rifle': 1}
        for resource, cost in [('steel', 10000), ('components', 2000), ('credits', 10000)]:
            assert after['balances'][resource] == before['balances'][resource] - cost
        base = {'commander_id': option['id']}
        equipped = command(operator, f'/{wid}/commanders/change', {**base, 'action': 'equip', 'item': 'field_rifle'})
        assert equipped.status_code == 200, equipped.text
        wearing = listing(operator, wid)
        assert wearing['inventory']['field_rifle'] == 0
        assert wearing['commanders'][0]['equipment'] == {'weapon': 'field_rifle'}
        assert wearing['commanders'][0]['attributes']['warfare'] == after['commanders'][0]['attributes']['warfare'] + 4
        returned = command(operator, f'/{wid}/commanders/change', {**base, 'action': 'unequip', 'slot': 'weapon'})
        assert returned.status_code == 200, returned.text
        assert listing(operator, wid)['inventory'] == {'field_rifle': 1}
        with sessions() as db:
            assert db.scalar(select(func.sum(EquipmentLedger.delta)).where(
                EquipmentLedger.city_id == cid, EquipmentLedger.item == 'field_rifle')) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.city_id == cid, Ledger.reason == 'equipment_crafting')) == 3


def test_http_boundaries_and_expired_candidate_revalidate_current_world_time():
    with player(admin=True) as operator:
        wid, _ = prepared(operator)
        old = listing(operator, wid)['candidates'][0]['id']
        url = f'/api/v1/worlds/{wid}/commanders/acquire'
        assert operator.post(url, json={'candidate_id': old}).status_code == 422
        csrf = operator.headers.pop('x-csrf-token')
        try:
            assert acquire(operator, wid, old).status_code == 403
        finally:
            operator.headers['x-csrf-token'] = csrf
        advance(operator, wid, 24 * 3600)
        expired = acquire(operator, wid, old)
        assert expired.status_code == 409 and expired.json()['detail'] == 'commander_candidate_expired'


def test_actual_battle_records_commander_factor_xp_once_and_defeat_recovers_without_power_loss():
    with player(admin=True) as operator:
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, cid = prepared(operator)
        assert recruit(operator, wid, count=3).status_code == 200
        advance(operator, wid, 9000)
        with sessions() as db:
            aid = str(db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid)))
        option = min(listing(operator, wid)['candidates'], key=lambda c: c['credits_milli'])
        assert acquire(operator, wid, option['id']).status_code == 200
        assignment = {'commander_id': option['id'], 'action': 'assign', 'role': 'army', 'target_id': aid}
        assert command(operator, f'/{wid}/commanders/change', assignment).status_code == 200

        multiplier = listing(operator, wid)['commanders'][0]['army_attack_permille']
        key = uuid4()
        payload = battle_body(aid, enemy_units=[{'unit': 'frost_riflemen', 'count': 1}])
        fought = admin_command(operator, f'/worlds/{wid}/skirmish', payload, key)
        assert fought.status_code == 200, fought.text
        assert admin_command(operator, f'/worlds/{wid}/skirmish', payload, key).json() == fought.json()
        bid = fought.json()['result']['battle_id']
        report = operator.get(f'/api/v1/worlds/{wid}/reports/{bid}').json()
        effect = report['effects']['commander']
        assert effect['id'] == option['id'] and effect['attack_permille'] == multiplier > 1000
        assert effect['experience_gained'] > 0 and effect['condition'] == 'ready'
        assert report['attacker_initial']['commander_attack_permille'] == multiplier
        assert report['defender_initial']['commander_attack_permille'] == 1000
        assert command(operator, f'/{wid}/commanders/change',
            {'commander_id': option['id'], 'action': 'assign'}).status_code == 200
        assert operator.get(f'/api/v1/worlds/{wid}/reports/{bid}/replay').json()['matches']
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(
                CommanderReward.commander_id == UUID(option['id']))) == 1
            assert db.get(Commander, UUID(option['id'])).experience == effect['experience_gained']
        assert command(operator, f'/{wid}/commanders/change', assignment).status_code == 200
        lost = admin_command(operator, f'/worlds/{wid}/skirmish', battle_body(aid))
        assert lost.status_code == 200, lost.text
        wounded = listing(operator, wid)['commanders'][0]
        assert wounded['condition'] == 'wounded' and wounded['role'] is None
        xp = wounded['experience']
        assert command(operator, f'/{wid}/commanders/change', assignment).status_code == 409
        advance(operator, wid, 6 * 3600)
        recovered = listing(operator, wid)['commanders'][0]
        assert recovered['condition'] == 'ready' and recovered['experience'] == xp
        assert command(operator, f'/{wid}/commanders/change', assignment).status_code == 200


def test_same_world_player_cannot_read_or_modify_another_commanders_or_army():
    with player(admin=True) as operator, player(admin=True) as other:
        wid, cid = prepared(operator)
        joined = command(other, f'/{wid}/join', {'city_name': 'Other Commander City', 'faction': 'iron_rail'})
        assert joined.status_code == 200, joined.text
        option = listing(operator, wid)['candidates'][0]
        assert acquire(operator, wid, option['id']).status_code == 200
        assert listing(other, wid)['commanders'] == []
        response = command(other, f'/{wid}/commanders/change',
            {'commander_id': option['id'], 'action': 'assign'})
        assert response.status_code == 404
        with sessions() as db:
            foreign_army = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id != cid))
        response = command(operator, f'/{wid}/commanders/change', {'commander_id': option['id'],
            'action': 'assign', 'role': 'army', 'target_id': str(foreign_army)})
        assert response.status_code == 404
        assert acquire(other, wid, option['id']).json()['detail'] == 'commander_candidate_expired'


def test_earned_level_unlocks_one_real_skill_and_changes_next_battle_snapshot():
    with player(admin=True) as operator:
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, cid = prepared(operator)
        policy = command(operator, f'/{wid}/city/survival', {'setting': 1, 'automation': True,
            'reserve_hours': 1, 'priorities': ['heating', 'food', 'civic', 'industry', 'construction', 'extraction']})
        assert policy.status_code == 200, policy.text
        trained = recruit(operator, wid, count=40)
        assert trained.status_code == 200, trained.text
        advance(operator, wid, 9000)
        with sessions() as db:
            aid = str(db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid)))
        candidate = min(listing(operator, wid)['candidates'], key=lambda c: c['credits_milli'])
        assert acquire(operator, wid, candidate['id']).status_code == 200
        base = {'commander_id': candidate['id']}
        assigned = command(operator, f'/{wid}/commanders/change',
            {**base, 'action': 'assign', 'role': 'army', 'target_id': aid})
        assert assigned.status_code == 200, assigned.text
        assert operator.get(f'/api/v1/worlds/{wid}/military').json()['supply_permille'] == 1000
        fought = admin_command(operator, f'/worlds/{wid}/skirmish',
            battle_body(aid, enemy_units=[{'unit': 'frost_riflemen', 'count': 25}]))
        assert fought.status_code == 200, fought.text
        grown = listing(operator, wid)['commanders'][0]
        assert grown['level'] >= 2 and grown['skill_points'] >= 1
        learned = command(operator, f'/{wid}/commanders/change',
            {**base, 'action': 'learn', 'skill': 'warfare_training'})
        assert learned.status_code == 200, learned.text
        skilled = listing(operator, wid)['commanders'][0]
        assert skilled['skills'] == {'warfare_training': 1}
        assert skilled['skill_points'] == grown['skill_points'] - 1
        assert skilled['army_attack_permille'] == grown['army_attack_permille'] + 4
        fought = admin_command(operator, f'/worlds/{wid}/skirmish',
            battle_body(aid, enemy_units=[{'unit': 'frost_riflemen', 'count': 1}]))
        assert fought.status_code == 200, fought.text
        bid = fought.json()['result']['battle_id']
        report = operator.get(f'/api/v1/worlds/{wid}/reports/{bid}').json()
        assert report['attacker_initial']['commander_attack_permille'] == skilled['army_attack_permille']
