"""Real deterministic multi-owner combat, without database/result mocks."""
import copy
import random
from dataclasses import replace
from time import perf_counter
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_snapshot import (
    CoalitionSnapshot, replay, restore_result, restore_snapshot, result_adapter, snapshot_adapter,
)
from app.combat.engine import Environment, Side, Stack, simulate as legacy_simulate
from app.combat.rules import MilitaryCatalog
from app.combat.snapshot import fingerprint
from app.factions.rules import FactionCombat
from tests.test_combat import military, simple

ENVIRONMENT = Environment('frozen_plains', -20)


def formation(n, *, side=None, owner=None, city=None):
    return Formation(UUID(int=n), UUID(int=city or 1000+n), UUID(int=owner or 2000+n),
        side or Side((Stack('unit:frost_riflemen', 'frost_riflemen', 1),)))


def test_same_units_in_distinct_armies_share_one_attack_budget_and_keep_separate_wounds():
    a, d, ally = formation(1), formation(2), formation(3)
    result = simulate(simple(attack=100), (a,), (d, ally), ENVIRONMENT, 1)
    hits = result.rounds[0].attacker_hits
    assert len(hits) == 2 and sum(h.damage_milli for h in hits) == 100000
    assert {h.target for h in hits} == {f'{d.army_id}:unit:frost_riflemen', f'{ally.army_id}:unit:frost_riflemen'}
    assert [f.survivors[0].wound_milli for f in result.defenders] == [50000, 50000]
    assert all(f.initial.side.stacks[0].identifier == 'unit:frost_riflemen' for f in result.defenders)
    # Both defenders fire from the same pre-round snapshot even as attacker dies.
    assert len(result.rounds[0].defender_hits) == 2
    assert result.attackers[0].survivors[0].count == 0


def test_each_owner_retains_own_supply_commander_frost_attack_and_target_armor():
    data = simple(attack=10).model_dump()
    data['units']['frost_riflemen'].update(armor=100, penetration=40, frost_resistance=0)
    catalog = MilitaryCatalog.model_validate(data)
    high = Side((Stack('unit', 'frost_riflemen', 100),), commander_attack_permille=1250,
        faction=FactionCombat(infantry_attack_permille=1200, frost_resistance=20, armor_permille=1200))
    low = Side((Stack('unit', 'frost_riflemen', 100),), supply_permille=0, commander_attack_permille=750)
    a, friend, d, ally = formation(1, side=high), formation(2, side=low), formation(3, side=high), formation(4, side=low)
    result = simulate(catalog, (a, friend), (d, ally), Environment('frozen_plains', -40), 2)
    hits = result.rounds[0].attacker_hits
    for hit in hits:
        empowered = hit.attacker.startswith(str(a.army_id))
        assert hit.supply == (1000 if empowered else 250)
        assert hit.commander == (1250 if empowered else 750)
        assert hit.weather == (800 if empowered else 600)
        assert hit.faction == (1200 if empowered else None)
        assert hit.armor == (333 if hit.target.startswith(str(d.army_id)) else 400)


def test_host_withdraws_independently_while_reinforcement_continues_defending():
    data = simple(attack=40).model_dump()
    data['units']['heavy_gunners']['hp'] = 10000
    catalog = MilitaryCatalog.model_validate(data)
    a = formation(1, side=Side((Stack('unit', 'heavy_gunners', 1),)))
    host = formation(2, side=Side((Stack('unit', 'frost_riflemen', 1),), morale=255))
    ally = formation(3, side=Side((Stack('unit', 'frost_riflemen', 10),)))
    result = simulate(catalog, (a,), (host, ally), ENVIRONMENT, 3)
    assert len(result.rounds) > 1
    first = result.rounds[0].defenders
    assert first[0].withdrawn and not first[1].withdrawn
    host_key = f'{host.army_id}:unit'
    assert any(h.attacker == host_key for h in result.rounds[0].defender_hits)
    assert all(h.attacker != host_key for row in result.rounds[1:] for h in row.defender_hits)
    assert all(h.target != host_key for row in result.rounds[1:] for h in row.attacker_hits)
    assert result.defenders[0].survivors[0].count == 1
    assert result.defenders[0].morale == first[0].morale
    assert result.defenders[0].survivors[0].wound_milli > 0


def test_faction_morale_resistance_uses_each_formation_own_damage_denominator():
    resistant = formation(2, side=Side((Stack('unit', 'frost_riflemen', 1),),
        faction=FactionCombat(morale_loss_permille=800)))
    ordinary = formation(3)
    result = simulate(simple(attack=40), (formation(1),), (resistant, ordinary), ENVIRONMENT, 3)
    assert tuple(f.morale for f in result.rounds[0].defenders) == (680, 600)
    assert tuple(f.survivors[0].wound_milli for f in result.defenders) == (20000, 20000)


def test_low_initial_morale_is_not_borrowed_from_allied_commander_or_recon():
    withdrawn = formation(2, side=Side((Stack('unit', 'frost_riflemen', 100),), morale=0))
    ready = formation(3)
    result = simulate(military(), (formation(1),), (withdrawn, ready), ENVIRONMENT, 4)
    assert result.defender_recon == military().units['frost_riflemen'].recon
    assert result.defenders[0].survivors == withdrawn.side.stacks and result.defenders[0].withdrawn
    assert all(not h.target.startswith(str(withdrawn.army_id)) for row in result.rounds for h in row.attacker_hits)


def test_canonical_army_and_stack_order_exact_replay_and_input_immutability():
    a = formation(1, side=Side((Stack('z', 'frost_riflemen', 30), Stack('a', 'heavy_gunners', 7))))
    d, ally = formation(2), formation(3)
    before = copy.deepcopy((a, d, ally))
    one = simulate(military(), (a,), (d, ally), ENVIRONMENT, 5)
    two = simulate(military(), (replace(a, side=replace(a.side, stacks=tuple(reversed(a.side.stacks)))),),
        (ally, d), ENVIRONMENT, 5)
    assert one == two and (a, d, ally) == before
    assert one.algorithm == ALGORITHM


def test_single_formation_zero_variance_preserves_existing_damage_morale_and_outcome():
    catalog = simple(attack=40)
    a, d = formation(1), formation(2)
    old = legacy_simulate(catalog, a.side, d.side, ENVIRONMENT, 6)
    new = simulate(catalog, (a,), (d,), ENVIRONMENT, 6)
    assert (new.winner, new.reason, new.military_content_hash) == (old.winner, old.reason, old.military_content_hash)
    assert new.attackers[0].survivors == old.attacker_survivors
    assert new.defenders[0].survivors == old.defender_survivors
    for nr, lr in zip(new.rounds, old.rounds, strict=True):
        assert nr.attackers[0].morale == lr.attacker_morale
        assert nr.defenders[0].morale == lr.defender_morale
        assert nr.attackers[0].losses == lr.attacker_losses
        assert nr.defenders[0].losses == lr.defender_losses
        assert [h.damage_milli for h in nr.attacker_hits] == [h.damage_milli for h in lr.attacker_hits]


@pytest.mark.parametrize('attack,morale,winner,reason', [
    (1, 1000, 'draw', 'round_limit'), (40, 1000, 'draw', 'mutual_retreat'),
    (100, 1000, 'draw', 'mutual_annihilation'), (10, 300, 'defender', 'retreat'),
])
def test_actual_rounds_produce_bounded_draw_annihilation_and_retreat(attack, morale, winner, reason):
    a = formation(1, side=Side((Stack('unit', 'frost_riflemen', 1),), morale=morale))
    result = simulate(simple(attack=attack), (a,), (formation(2),), ENVIRONMENT, 12)
    assert (result.winner, result.reason) == (winner, reason)
    assert result.rounds and len(result.rounds) <= 13


def test_ineligible_air_target_is_a_real_draw_without_fabricated_hits():
    aircraft = formation(2, side=Side((Stack('unit', 'scout_balloon', 1),)))
    result = simulate(military(), (formation(1),), (aircraft,), ENVIRONMENT, 13)
    assert (result.winner, result.reason) == ('draw', 'no_eligible_targets')
    assert not result.rounds


def test_coalition_bound_matches_hard_permission_times_order_limit():
    from app.combat.coalition import MAX_FORMATIONS
    assert MAX_FORMATIONS == 100*100+1
    with pytest.raises(ValueError, match='size'):
        simulate(military(), (formation(1),)*(MAX_FORMATIONS+1), (formation(2),), ENVIRONMENT, 14)


def test_many_million_unit_formations_resolve_as_bounded_stacks():
    side = Side((Stack('unit', 'frost_riflemen', 1_000_000),))
    aa = tuple(formation(n, side=side) for n in range(1, 17))
    dd = tuple(formation(n, side=side) for n in range(101, 117))
    started = perf_counter()
    result = simulate(military(), aa, dd, ENVIRONMENT, 15)
    elapsed = perf_counter()-started
    hits = sum(len(row.attacker_hits)+len(row.defender_hits) for row in result.rounds)
    assert len(result.attackers) == len(result.defenders) == 16
    assert hits <= 13*2*16*16
    print(f'32 million troops across32owned armies: {len(result.rounds)} phases, {hits} hits in {elapsed:.3f}s')


@pytest.mark.parametrize('bad', ['duplicate', 'both_sides', 'same_owner', 'forged_city', 'float', 'boolean', 'identity', 'empty'])
def test_invalid_or_conflicting_owned_formations_are_rejected(bad):
    a, d, friend = formation(1), formation(2), formation(3)
    aa, dd = (a,), (d,)
    if bad == 'duplicate':
        dd = (d, d)
    elif bad == 'both_sides':
        dd = (a,)
    elif bad == 'same_owner':
        dd = (replace(d, account_id=a.account_id),)
    elif bad == 'forged_city':
        dd = (d, replace(friend, city_id=d.city_id))
    elif bad in {'float', 'boolean'}:
        aa = (replace(a, side=Side((Stack('unit', 'frost_riflemen', 1.5 if bad == 'float' else True),))),)
    elif bad == 'identity':
        aa = (replace(a, army_id=str(a.army_id)),)
    else:
        aa = ()
    with pytest.raises(ValueError):
        simulate(military(), aa, dd, ENVIRONMENT, 7)


def test_same_owner_may_contribute_multiple_armies_without_collapsing_them():
    d, ally = formation(2), formation(3, owner=2002, city=1002)
    result = simulate(simple(attack=100), (formation(1),), (d, ally), ENVIRONMENT, 8)
    assert len(result.defenders) == 2
    assert result.defenders[0].initial.account_id == result.defenders[1].initial.account_id
    assert result.defenders[0].initial.army_id != result.defenders[1].initial.army_id


@pytest.mark.parametrize('wound,shares', [(0, (33333, 66667)), (99000, (333, 667))])
def test_allied_damage_credit_is_capped_to_real_health_and_not_duplicated_as_overkill(wound, shares):
    a = formation(1)
    ally = formation(2, side=Side((Stack('unit:frost_riflemen', 'frost_riflemen', 2),)))
    d = formation(3, side=Side((Stack('unit:frost_riflemen', 'frost_riflemen', 1, wound),)))
    result = simulate(simple(attack=100), (a, ally), (d,), ENVIRONMENT, 8)
    assert tuple(p.damage_dealt_milli for p in result.attackers) == shares
    assert sum(result.rounds[0].attacker_damage_credit.values()) == 100000-wound
    assert sum(hit.damage_milli for hit in result.rounds[0].attacker_hits) == 300000


def test_v2_snapshot_result_effect_integrity_and_owned_report_source():
    catalog, a, d, ally = military(), formation(1), formation(2), formation(3)
    snapshot = CoalitionSnapshot(2, ALGORITHM, 'explicit-test-catalog', catalog, 9, ENVIRONMENT, (a,), (d, ally), ally.army_id)
    result = simulate(catalog, (a,), (d, ally), ENVIRONMENT, 9)
    payload = snapshot_adapter.dump_python(snapshot, mode='json', exclude_none=True)
    full = result_adapter.dump_python(result, mode='json', exclude_none=True)
    effects = {'owner': str(ally.account_id), 'army': str(ally.army_id)}
    restored = restore_snapshot(payload, fingerprint(payload))
    stored = restore_result(full, effects, fingerprint({'result': full, 'effects': effects}))
    assert restored == snapshot and stored == result and replay(restored, stored)
    assert not replay(replace(restored, seed=10), stored)
    with pytest.raises(RuntimeError, match='integrity'):
        restore_snapshot({**payload, 'seed': 10}, fingerprint(payload))
    with pytest.raises(RuntimeError, match='integrity'):
        restore_result(full, {**effects, 'army': str(d.army_id)}, fingerprint({'result': full, 'effects': effects}))
    bad = {**payload, 'source_army_id': str(UUID(int=999))}
    with pytest.raises(RuntimeError, match='not a participant'):
        restore_snapshot(bad, fingerprint(bad))
    bad = {**payload, 'version': 1}
    with pytest.raises(RuntimeError, match='Unsupported'):
        restore_snapshot(bad, fingerprint(bad))
    bad = {**payload, 'seed': True}
    with pytest.raises(ValidationError):
        restore_snapshot(bad, fingerprint(bad))
    bad = {**payload, 'environment': {'terrain': 'unknown', 'temperature': -20}}
    with pytest.raises(ValueError, match='environment'):
        restore_snapshot(bad, fingerprint(bad))
    with pytest.raises(RuntimeError, match='not a participant'):
        replay(replace(snapshot, source_army_id=UUID(int=999)), stored)


def test_generated_multi_owner_battles_conserve_each_army_and_never_mutate_inputs():
    generator = random.Random(80143)
    catalog = military()
    profiles = {**catalog.units, **catalog.defenses}
    for case in range(25):
        parties = []
        for offset in (0, 100):
            formations = []
            for n in range(1, generator.randint(2, 5)):
                names = generator.sample(list(profiles), generator.randint(1, 5))
                side = Side(tuple(Stack(name, name, generator.randint(1, 100)) for name in names),
                    morale=generator.randint(100, 1000), supply_permille=generator.randint(0, 1000),
                    commander_attack_permille=generator.randint(750, 1250))
                formations.append(formation(offset+n, side=side))
            parties.append(tuple(formations))
        before = copy.deepcopy(parties)
        result = simulate(catalog, parties[0], parties[1], ENVIRONMENT, case)
        assert parties == before
        for states, rounds_field in [(result.attackers, 'attackers'), (result.defenders, 'defenders')]:
            for state in states:
                initial = {s.identifier: s.count for s in state.initial.side.stacks}
                for stack in state.survivors:
                    loss = sum(f.losses[stack.identifier] for row in result.rounds
                        for f in getattr(row, rounds_field) if f.army_id == state.initial.army_id)
                    assert initial[stack.identifier] == stack.count+loss
                    assert 0 <= stack.wound_milli < profiles[stack.unit].hp*1000
            damaged = result.defenders if rounds_field == 'attackers' else result.attackers
            actual_hp_loss = sum(sum(s.count*profiles[s.unit].hp*1000-s.wound_milli for s in f.initial.side.stacks)
                -sum(s.count*profiles[s.unit].hp*1000-s.wound_milli for s in f.survivors) for f in damaged)
            assert sum(f.damage_dealt_milli for f in states) == actual_hp_loss
        assert len(result.rounds) <= catalog.combat.maximum_rounds+1
