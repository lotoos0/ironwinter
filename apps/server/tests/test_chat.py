"""Real HTTP, test-only catalog, remembered contact and regional boundaries."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

from sqlalchemy import select

from app.admin.models import AdminAudit
from app.cities.models import City
from app.communication.models import ChatReport, ChatSilence, Message
from app.communication.service import RETENTION, purge, visible
from app.database import sessions
from app.worlds.models import WorldClock
from tests.test_alliance_service import alliance_catalog
from tests.test_city import command, player
from tests.test_relations_api import discover, setup


def test_chat_quota_counts_new_sends_across_worlds_but_preserves_receipt_recovery():
    with player(admin=True) as gm, player() as first, player() as second:
        with alliance_catalog():
            wid, _ = setup(gm, first, second)
            other, _ = setup(gm, first, second)
        path = f'/{wid}/chat'
        body = dict(channel='global', body='Final delivery')
        for i in range(19):
            assert command(first, path, dict(body, body=str(i))).status_code == 200
        key = uuid4()
        final = command(first, path, body, key)
        assert final.status_code == 200
        assert command(first, f'/{other}/chat', body).status_code == 429
        assert command(first, path, body).status_code == 429
        assert command(first, path, body, key).json() == final.json()
        assert command(first, path, dict(body, body='different'), key).status_code == 409
        assert command(second, path, body).status_code == 200
        rows = second.get('/api/v1/worlds' + path + '?channel=global').json()
        assert len(rows) == 21 and len({m['id'] for m in rows}) == 21
        assert second.get(f'/api/v1/worlds/{other}/chat?channel=global').json() == []
        assert command(first, path + '/reports', dict(message_id=rows[0]['id'], category='spam')).status_code == 200


def test_private_inbox_filters_reports_moderation_and_expiry():
    with player(admin=True) as gm, player() as first, player() as peer, player() as third:
        with alliance_catalog():
            wid, (a, b, c) = setup(gm, first, peer, third)
            other, _ = setup(gm, first, peer)
        path = f'/{wid}/chat'
        url = '/api/v1/worlds' + path
        with sessions.begin() as db:
            revision = db.get_one(WorldClock, wid).revision
            db.get_one(City, a).region = db.get_one(City, b).region = 1
            db.get_one(City, c).region = 2
        for bad in (' ', 'x'*501, 'a\nb', 'a\u202eb'):
            assert command(first, path, dict(channel='global', body=bad)).status_code == 422
        assert first.post(url, json=dict(channel='global', body='x'),
            headers={'Idempotency-Key': str(uuid4()), 'X-CSRF-Token': 'bad'}).status_code == 403
        assert command(first, path, dict(channel='global', body='x', recipient_id=str(b))).status_code == 422
        assert command(first, path, dict(channel='private', body='x', recipient_id=str(b))).status_code == 404
        assert command(first, path, dict(channel='regional', body='near')).status_code == 200
        assert peer.get(url+'?channel=regional').json()[0]['body'] == 'near'
        assert third.get(url+'?channel=regional').json() == []
        assert peer.get(f'/api/v1/worlds/{other}/chat?channel=regional').json() == []
        assert command(first, path, dict(channel='global', body='hello')).status_code == 200
        assert command(first, path, dict(channel='global', body='hello again')).status_code == 200
        latest, = third.get(url+'?channel=global&limit=1').json()
        assert latest['body'] == 'hello again' and 'account_id' not in latest
        older, = third.get(url+'?channel=global&before='+latest['id']).json()
        assert older['body'] == 'hello'
        private = dict(channel='private', recipient_id=str(a), body='<img src=x> private')
        barrier = Barrier(2)
        key = uuid4()

        def post(_):
            barrier.wait(timeout=10)
            return command(peer, path, private, key)

        with ThreadPoolExecutor(max_workers=2) as pool:
            sent, retry = pool.map(post, range(2))
        assert sent.status_code == retry.status_code == 200 and sent.json() == retry.json()
        assert private['body'] not in sent.text
        item, = first.get(url+'?channel=private').json()
        assert item['body'] == private['body'] and item['sender_id'] == str(b)
        assert third.get(url+'?channel=private').json() == []
        with sessions() as db:
            now = datetime.now(UTC)
            for cid in (a, b, c):
                city = db.get_one(City, cid)
                feed = list(db.scalars(visible(db, city, now)))
                for channel in ('global', 'regional', 'private', 'alliance'):
                    scoped = db.scalars(visible(db, city, now, channel))
                    assert {row.id for row in scoped} == {row.id for row in feed if row.channel == channel}
        assert third.get(url+'?channel=private&before='+item['id']).status_code == 404
        report = dict(message_id=item['id'], category='abuse')
        assert command(third, path+'/reports', report).status_code == 404
        assert command(peer, path+'/reports', report).status_code == 404
        assert command(first, path+'/reports', report).status_code == 200
        assert command(first, path+'/reports', report).status_code == 200
        assert first.get(url+'/moderation').status_code == 403
        queue = '/api/v1/admin/chat/worlds'
        assert first.get(queue).status_code == 403
        assert any(w['world_id'] == str(wid) and w['pending'] == 1 for w in gm.get(queue).json())
        case, = gm.get(url+'/moderation').json()
        assert case['body'] == private['body'] and 'reporter_id' not in case
        for mode in ('mute', 'block', 'clear'):
            assert command(first, path+'/filters', dict(other_id=str(b), mode=mode)).status_code == 200
            if mode != 'clear':
                assert first.get(url+'?channel=private').json() == []
                assert first.get(url+'/filters').json()[0]['mode'] == mode
                assert peer.get(url+'/filters').json() == []
            if mode == 'block':
                assert command(peer, path, private).status_code == 404
        assert first.get(url+'?channel=private').json() == [item]
        decision = dict(message_id=item['id'], decision='silence_24h', reason='Validated abuse report')
        assert command(peer, path+'/moderation', decision).status_code == 403
        key = uuid4()
        assert command(gm, path+'/moderation', decision, key).status_code == 200
        assert command(gm, path+'/moderation', decision, key).status_code == 200
        assert gm.get(url+'/moderation').json() == []
        assert all(w['world_id'] != str(wid) for w in gm.get(queue).json())
        assert first.get(url+'?channel=private').json() == []
        assert command(peer, path, private).status_code == 403
        with sessions.begin() as db:
            audit, = db.scalars(select(AdminAudit).where(AdminAudit.world_id == wid,
                AdminAudit.action == 'chat_silence_24h'))
            assert private['body'] not in str(audit.details)
            assert db.get_one(WorldClock, wid).revision == revision
            db.get_one(ChatSilence, (wid, b)).until = datetime.now(UTC) - timedelta(seconds=1)
            db.get_one(Message, (wid, UUID(item['id']))).sent_at = datetime.now(UTC) - RETENTION
            db.get_one(Message, (wid, UUID(older['id']))).sent_at = datetime.now(UTC) - RETENTION
        assert command(peer, path, private).status_code == 200
        assert third.get(url+'?channel=global').json() == [latest]
        with sessions.begin() as db:
            purge(db, datetime.now(UTC))
        with sessions() as db:
            assert db.get(Message, (wid, UUID(item['id']))) is None
            assert db.get(ChatReport, (wid, UUID(item['id']), a)) is None
            assert db.get(Message, (wid, UUID(latest['id']))) is not None


def test_alliance_access_starts_at_last_acceptance():
    with player(admin=True) as gm, player() as first, player() as second:
        with alliance_catalog():
            wid, (a, b) = setup(gm, first, second)
        discover(wid, first, b)
        root = f'/{wid}/alliances'
        path = f'/{wid}/chat'
        url = '/api/v1/worlds' + path + '?channel=alliance'
        aid = command(first, root, {'name': 'Ice League'}).json()['result']['alliance_id']
        msg = dict(channel='alliance', body='before', alliance_id=aid)
        assert command(first, path, msg).status_code == 200
        for rev in (1, 4):
            assert second.get(url).status_code == 404
            assert command(second, path, msg).status_code == 404
            assert command(first, root + '/actions', dict(alliance_id=aid, action='invite',
                target_id=str(b), expected_alliance_revision=rev)).status_code == 200
            offer, = second.get('/api/v1/worlds' + root).json()['incoming']
            assert command(second, root + '/actions', dict(alliance_id=aid, action='accept',
                invitation_id=offer['invitation_id'], expected_alliance_revision=rev+1)).status_code == 200
            assert second.get(url).json() == []
            assert command(first, path, dict(msg, body='during')).status_code == 200
            assert second.get(url).json()[0]['body'] == 'during'
            assert command(second, root+'/actions', dict(alliance_id=aid, action='leave',
                expected_alliance_revision=rev+2)).status_code == 200
        assert second.get(url).status_code == 404
