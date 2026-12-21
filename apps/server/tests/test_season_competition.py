"""Public v31. Controlled seed and time, plus remembered contact for alliance invitations."""
from contextlib import ExitStack
from unittest.mock import patch
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.database import sessions
from app.economy.models import EconomyCheckpoint
from app.season_clock import DAY_US
from app.standings import FinalStandings
from app.worker import process_world
from app.worlds.models import WorldClock
from tests.test_city import admin_command, command, player
from tests.test_relations_api import discover


def settle(wid, speed, end, at):
    with sessions.begin() as db:
        clock = db.get_one(WorldClock, wid, with_for_update=True)
        assert clock.game_us <= at and clock.speed == speed
        clock.paused = True
        clock.game_us = at
    if at == 0:
        return
    for _ in range(128):
        assert process_world(wid)
        with sessions() as db:
            if at == end:
                if db.get(FinalStandings, wid):
                    return
            elif db.scalar(select(func.min(EconomyCheckpoint.settled_us)).where(
                    EconomyCheckpoint.world_id == wid)) == at:
                return
    pytest.fail(f'Unsettled season at {at}')


def form_pair(wid, leader, peer, target, name):
    discover(wid, leader, target)
    path = f'/{wid}/alliances'
    formed = command(leader, path, dict(name=name))
    assert formed.status_code == 200, formed.text
    aid = formed.json()['result']['alliance_id']
    invite = command(leader, path + '/actions', dict(alliance_id=aid, action='invite',
                     expected_alliance_revision=1, target_id=str(target)))
    assert invite.status_code == 200, invite.text
    incoming, = peer.get('/api/v1/worlds' + path).json()['incoming']
    result = command(peer, path + '/actions', dict(alliance_id=aid, action='accept',
                     expected_alliance_revision=2, invitation_id=incoming['invitation_id']))
    assert result.status_code == 200, result.text
    return aid


@pytest.mark.parametrize('days,speed,seed', [(90, 1, 46), (120, 5, 1213), (180, 10, 9157)])
def test_four_factions_staggered_entry_and_final_winter_overtake(days, speed, seed):
    with player(admin=True) as gm, ExitStack() as stack:
        players = [stack.enter_context(player()) for _ in range(4)]
        factions = ['foundry', 'black_oil', 'iron_rail', 'eternal_flame']
        with patch('app.worlds.service.secrets.randbits', return_value=seed):
            created = admin_command(gm, '/worlds', dict(mode='public', ruleset='multiplayer-1',
                name='Winter League', speed=speed, season_days=days, reason='Season competition rehearsal'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        url = f'/api/v1/worlds/{wid}/season'
        ranking = url + '/standings'
        teams = ranking + '?alliance=true'
        cities = []
        end = days * DAY_US

        def settle_at(at):
            settle(wid, speed, end, at)

        def build(client, plot, building):
            order = command(client, f'/{wid}/city/construction', dict(plot=plot, building=building))
            assert order.status_code == 200, order.text

        for index, (eighth, phase) in enumerate([(0, 'awakening'), (1, 'expansion'),
                                                   (3, 'resource_wars'), (6, 'final_winter')]):
            start = end * eighth // 8
            settle_at(start)
            client = players[index]
            joined = command(client, f'/{wid}/join', dict(city_name=f'Fort {index}', faction=factions[index]))
            assert joined.status_code == 200, joined.text
            cities.append(UUID(joined.json()['result']['city_id']))
            assert client.get(url).json()['phase'] == phase
            assert sorted(row['score'] for row in client.get(ranking).json()) == [0] + [30] * index
            build(client, 2, 'coal_mine')
            settle_at(start + DAY_US // 4)
            assert [row['score'] for row in client.get(ranking).json()] == [30] * (index + 1)

            if days == 120 and index == 1:
                form_pair(wid, players[0], players[1], cities[1], 'Northern League')

        if days == 120:
            southern = form_pair(wid, players[2], players[3], cities[3], 'Southern League')
            assert [r['score'] for r in players[0].get(teams).json()] == [60, 60]
        build(players[-1], 3, 'greenhouse')
        settle_at(start + DAY_US // 2)
        live = players[0].get(ranking).json()
        assert live[0]['name'] == 'Fort 3' and [r['score'] for r in live] == [60, 30, 30, 30]
        if days == 120:
            final_teams = players[1].get(teams).json()
            assert [r['score'] for r in final_teams] == [90, 60]
            assert final_teams[0]['id'] == southern
        settle_at(end)
        if days == 120:
            left = command(players[3], f'/{wid}/alliances/actions', dict(alliance_id=southern,
                           action='leave', expected_alliance_revision=3))
            assert left.status_code == 200, left.text
            assert all(client.get(teams).json() == final_teams for client in players)
        for client in players:
            assert client.get(ranking).json() == live
            assert client.get(url).json()['archived']
        medals = [client.get('/api/v1/worlds/season/medals').json() for client in players]
        assert [m['place'] for m in medals[-1]] == [1]
        assert sorted(m['place'] for group in medals for m in group) == [1, 2, 3]


@pytest.mark.parametrize('rotation', range(4))
def test_final_winter_food_recovery_without_grants(rotation):
    factions = ['foundry', 'black_oil', 'iron_rail', 'eternal_flame']
    factions = factions[rotation:] + factions[:rotation]
    with player(admin=True) as gm, ExitStack() as stack:
        players = [stack.enter_context(player()) for _ in factions]
        with patch('app.worlds.service.secrets.randbits', return_value=1213):
            created = admin_command(gm, '/worlds', dict(mode='public', ruleset='multiplayer-1',
                name=f'Winter Recovery {rotation}', speed=5, season_days=120, reason='Verify recovery from shortages'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        url = f'/api/v1/worlds/{wid}/city'
        end = 120 * DAY_US
        settle(wid, 5, end, 0)
        for client, faction in zip(players, factions, strict=True):
            joined = command(client, f'/{wid}/join', dict(city_name=faction.title().replace('_', ' '), faction=faction))
            assert joined.status_code == 200, joined.text
            assert command(client, f'/{wid}/city/construction', dict(plot=2, building='coal_mine')).status_code == 200
        settle(wid, 5, end, 90 * DAY_US)
        for client in players:
            low = client.get(url).json()
            assert low['population'] == 20 and low['balances']['food'] == 0
            policy = dict(setting=1, automation=True, reserve_hours=1,
                          priorities=['heating', 'food', 'construction', 'extraction', 'industry', 'civic'])
            assert command(client, f'/{wid}/city/survival', policy).status_code == 200
            build = command(client, f'/{wid}/city/construction', dict(plot=3, building='greenhouse'))
            assert build.status_code == 200, build.text
        settle(wid, 5, end, end)
        for client in players:
            city = client.get(url).json()
            assert city['population'] == 100 and city['balances']['food'] > 0, (
                city['faction'], city['population'], city['balances'], city['survival']['stability'])
            assert city['survival']['stability'] == 1000
        rows = players[0].get(f'/api/v1/worlds/{wid}/season/standings').json()
        assert [row['score'] for row in rows] == [60] * 4


@pytest.mark.parametrize('seed,rotation', [(46, 0), (1213, 1), (9157, 2)])
def test_active_leagues_across_all_phases(seed, rotation):
    """Two competing pairs pay for orders in every phase with no resource grants."""
    factions = ['foundry', 'black_oil', 'iron_rail', 'eternal_flame']
    factions = factions[rotation:] + factions[:rotation]
    with player(admin=True) as gm, ExitStack() as stack:
        players = [stack.enter_context(player()) for _ in factions]
        with patch('app.worlds.service.secrets.randbits', return_value=seed):
            created = admin_command(gm, '/worlds', dict(mode='public', ruleset='multiplayer-1',
                name=f'Active League {seed}', speed=5, season_days=120, reason='Compare active pairs'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        url = f'/api/v1/worlds/{wid}/season/standings'
        teams = url + '?alliance=true'
        end = 120 * DAY_US
        settle(wid, 5, end, 0)
        cities = []
        for client, faction in zip(players, factions, strict=True):
            joined = command(client, f'/{wid}/join', dict(city_name=faction.title().replace('_', ' '), faction=faction))
            assert joined.status_code == 200, joined.text
            cities.append(UUID(joined.json()['result']['city_id']))
        north = form_pair(wid, players[0], players[1], cities[1], 'Northern League')
        south = form_pair(wid, players[2], players[3], cities[3], 'Southern League')

        def orders(indices, plot, kind):
            for i in indices:
                response = command(players[i], f'/{wid}/city/construction', dict(plot=plot, building=kind))
                assert response.status_code == 200, (seed, factions[i], kind, response.text)

        orders(range(4), 2, 'coal_mine')
        settle(wid, 5, end, DAY_US // 4)
        orders(range(4), 3, 'greenhouse')
        settle(wid, 5, end, DAY_US // 2)
        assert [row['score'] for row in players[0].get(teams).json()] == [120, 120]
        for day, plot, building, bonus, expected in [
            (15, 4, 'housing', [0], {north: 210, south: 180}),
            (45, 5, 'iron_mine', [2, 3], {north: 270, south: 300}),
            (90, 6, 'barracks', [0, 1], {north: 390, south: 360}),
        ]:
            settle(wid, 5, end, day * DAY_US)
            orders(range(4), plot, building)
            settle(wid, 5, end, day * DAY_US + DAY_US // 4)
            # Plot 8 requires a command center upgrade. Improve the existing homes in winter.
            orders(bonus, 7 if day != 90 else 4, 'housing')
            settle(wid, 5, end, day * DAY_US + DAY_US // 2)
            standings = players[0].get(teams).json()
            assert {row['id']: row['score'] for row in standings} == expected, (seed, day, standings)
            assert standings[0]['rank'] == 1 and standings[0]['id'] == max(expected, key=expected.get)
            assert players[3].get(teams).json() == standings
        settle(wid, 5, end, end)
        for client in players:
            assert client.get(teams).json() == standings
            assert [r['score'] for r in client.get(url).json()] == [210, 180, 180, 180]
