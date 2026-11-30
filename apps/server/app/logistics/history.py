"""Append-only owned rail-work snapshots, independent of active track reservations."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.logistics.models import RailTrack, RailWorkEdge
from app.simulation.models import Job
from app.worlds.models import World


def record(db: Session, world: World, city: City, job: Job, tracks: list[RailTrack]) -> None:
    if (job.kind not in {'rail', 'rail_repair'} or job.world_id != world.id or job.city_id != city.id
            or not 1 <= len(tracks) <= 64 or len({t.id for t in tracks}) != len(tracks)):
        raise ValueError('Invalid owned rail work history')
    for ordinal, track in enumerate(sorted(tracks, key=lambda t: (t.a_x, t.a_y, t.b_x, t.b_y))):
        if (track.world_id != world.id or track.city_id != city.id or track.account_id != city.account_id
                or track.catalog_id != world.catalog_id or track.job_id != job.id):
            raise ValueError('Rail work history cannot cross ownership or jobs')
        db.add(RailWorkEdge(world_id=world.id, job_id=job.id, ordinal=ordinal, city_id=city.id,
            account_id=city.account_id, catalog_id=world.catalog_id, job_kind=job.kind,
            snapshot_status='recorded', track_id=track.id, a_x=track.a_x, a_y=track.a_y,
            b_x=track.b_x, b_y=track.b_y, condition_before=track.condition))
    db.flush()


def verify(db: Session, world: World, city: City, job: Job, tracks: list[RailTrack]) -> None:
    rows = list(db.scalars(select(RailWorkEdge).where(RailWorkEdge.world_id == world.id,
        RailWorkEdge.job_id == job.id).order_by(RailWorkEdge.ordinal)))
    if not rows or any((row.city_id, row.account_id, row.catalog_id, row.job_kind) !=
                       (city.id, city.account_id, world.catalog_id, job.kind) for row in rows):
        raise RuntimeError('Missing or foreign rail work provenance')
    if len(rows) == 1 and rows[0].snapshot_status == 'legacy_unavailable':
        # Old unactivated internal jobs retain their honest migration marker.
        # Their active reservation still supplies authoritative completion state.
        return
    expected = {(t.id, t.a_x, t.a_y, t.b_x, t.b_y) for t in tracks}
    recorded = {(r.track_id, r.a_x, r.a_y, r.b_x, r.b_y) for r in rows if r.snapshot_status == 'recorded'}
    if (len(rows) != len(tracks) or [r.ordinal for r in rows] != list(range(len(rows)))
            or recorded != expected):
        raise RuntimeError('Rail work no longer matches its immutable edge snapshot')
