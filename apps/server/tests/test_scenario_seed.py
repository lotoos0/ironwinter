from uuid import UUID, uuid4

from sqlalchemy import select

from app.admin.models import AdminAudit
from app.database import sessions
from app.npc.models import Camp
from tests.test_city import admin_command, player


def test_seeded_development_worlds_reproduce_initial_pve_and_keep_separate_state():
    body = dict(name='Winter scenario', mode='development', ruleset='civic-progression-1',
                speed=5, seed='9223372036854775807', reason='Reproduce a world for PvE verification')
    with player(admin=True) as operator, player() as citizen:
        assert admin_command(citizen, '/worlds', body).status_code == 403
        assert admin_command(operator, '/worlds', dict(body, mode='public')).status_code == 422
        assert admin_command(operator, '/worlds', dict(body, seed='9223372036854775808')).status_code == 422
        key = uuid4()
        first = admin_command(operator, '/worlds', body, key)
        assert first.status_code == 201, first.text
        assert admin_command(operator, '/worlds', body, key).json() == first.json()
        second = admin_command(operator, '/worlds', dict(body, name='Winter scenario repeat'))
        assert second.status_code == 201, second.text
        worlds = [UUID(result.json()['world_id']) for result in (first, second)]
        assert worlds[0] != worlds[1]
        with sessions() as db:
            camps = [list(db.scalars(select(Camp).where(Camp.world_id == wid).order_by(Camp.x, Camp.y)))
                     for wid in worlds]
            layouts = [[(c.x, c.y, c.kind, c.units, c.loot) for c in rows] for rows in camps]
            assert layouts[0] and layouts[0] == layouts[1]
            assert {c.id for c in camps[0]}.isdisjoint(c.id for c in camps[1])
            audits = list(db.scalars(select(AdminAudit).where(AdminAudit.world_id.in_(worlds))))
            assert len(audits) == 2 and all(a.details['seed'] == body['seed'] for a in audits)
