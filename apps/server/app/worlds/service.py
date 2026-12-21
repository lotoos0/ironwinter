"""Server worlds and reusable idempotent command transaction boundary."""
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.content import Catalog, canonical, catalog_id, load_catalog
from app.models import Account
from app.security import digest
from app.simulation.clock import game_time
from app.simulation.models import Receipt
from app.worlds.models import CatalogVersion, Membership, World, WorldClock, WorldSeason
from app.worlds.schemas import ClockView, CommandResult, CreateWorld, WorldView


def clock_view(clock: WorldClock, now: datetime) -> ClockView:
    return ClockView(game_us=game_time(clock, now), server_time=now.isoformat(),
                     speed=clock.speed, paused=clock.paused, revision=clock.revision)


def world_view(world: World, joined: bool, speed: int) -> WorldView:
    return WorldView(id=world.id, name=world.name, mode=world.mode,
                     catalog_id=world.catalog_id, joined=joined, speed=speed)


def visible_world(db: Session, world_id: UUID, account_id: UUID, *, lock: bool) -> World:
    query = select(World).where(World.id == world_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    world = db.scalar(query)
    if world is None:
        raise HTTPException(404, "world_not_found")
    if world.mode != "public":
        account = db.get(Account, account_id)
        if account is None or not account.is_admin:
            raise HTTPException(404, "world_not_found")
    return world


def world_catalog(db: Session, world: World) -> Catalog:
    version = db.get(CatalogVersion, world.catalog_id)
    if version is None:
        raise RuntimeError("Missing immutable world catalog")
    catalog = Catalog.model_validate(version.data)
    if catalog_id(catalog) != world.catalog_id:
        raise RuntimeError("World catalog integrity failure")
    return catalog


def member(db: Session, world_id: UUID, account_id: UUID) -> Membership:
    membership = db.get(Membership, (world_id, account_id))
    if membership is None:
        raise HTTPException(404, "membership_not_found")
    return membership


def execute_command(
    db: Session, account_id: UUID, key: UUID, request_data: object,
    action: Callable[[], CommandResult],
    *, equivalent_requests: tuple[object, ...] = (),
) -> CommandResult:
    # Account -> world -> city/children is the universal command lock order.
    # The account lock also serializes the first insertion of an idempotency receipt.
    # NO KEY UPDATE serializes commands without blocking worker/outbox foreign-key
    # checks on the account, which would invert the account -> world lock order.
    db.scalar(select(Account).where(Account.id == account_id).with_for_update(key_share=True))
    request_hash = digest(canonical(request_data))
    previous = db.get(Receipt, (account_id, key))
    if previous:
        visible_world(db, previous.world_id, account_id, lock=False)
        if previous.request_hash != request_hash and not any(
            previous.request_hash == digest(canonical(candidate)) for candidate in equivalent_requests
        ):
            raise HTTPException(409, "idempotency_conflict")
        return CommandResult.model_validate(previous.response)
    result = action()
    db.add(Receipt(account_id=account_id, key=key, world_id=result.world_id,
                   request_hash=request_hash, response=result.model_dump(mode="json")))
    db.commit()
    return result


def create_world(db: Session, account_id: UUID, body: CreateWorld) -> CommandResult:
    # Local import avoids a domain import cycle; authorization is enforced in the service,
    # so operator CLI and future controllers cannot bypass the HTTP role check.
    from app.admin.service import require_admin
    require_admin(db, account_id)
    if body.manual_clock and body.mode != "development":
        raise HTTPException(422, "development_world_required")
    if body.season_days is not None and body.mode != "development" and body.ruleset != "multiplayer-1":
        raise HTTPException(422, "development_world_required")
    if body.seed is not None and (body.mode != "development" or not 0 <= int(body.seed) < 2**63):
        raise HTTPException(422, "invalid_scenario_seed")
    if body.ruleset in {"support-1", "alliance-1"} and body.mode != "development":
        raise HTTPException(409, "catalog_unavailable")
    try:
        catalog = load_catalog(body.ruleset)
    except (OSError, ValueError) as error:
        raise HTTPException(409, "catalog_unavailable") from error
    return initialize_world(db, account_id, body, catalog)


def initialize_world(db: Session, account_id: UUID, body: CreateWorld, catalog: Catalog) -> CommandResult:
    """Create clean initial state from an already authorized catalog choice."""
    from app.admin.service import audit
    version_id = catalog_id(catalog)
    db.execute(insert(CatalogVersion).values(id=version_id, data=catalog.model_dump(exclude_unset=True))
               .on_conflict_do_nothing(index_elements=[CatalogVersion.id]))
    now = datetime.now(UTC)
    world = World(id=uuid4(), name=body.name.strip(), mode=body.mode, owner_id=None,
                  catalog_id=version_id, seed=int(body.seed) if body.seed is not None else secrets.randbits(63),
                  created_at=now)
    db.add(world)
    db.flush()
    details: dict[str, str | int | bool] = {"mode": body.mode, "speed": body.speed, "catalog_id": version_id}
    if body.mode == "development":
        details["seed"] = str(world.seed)
        details["manual_clock"] = body.manual_clock
    days = body.season_days
    if days is None and catalog.version == "multiplayer-1":
        from app.season_clock import DEFAULT_SEASON_DAYS
        days = DEFAULT_SEASON_DAYS
    if days is not None:
        details["season_days"] = days
        db.add(WorldSeason(world_id=world.id, start_us=0, days=days))
    audit(db, account_id, world.id, "world_created", body.reason, details)
    clock = WorldClock(world_id=world.id, game_us=0, wall_anchor=now,
                       speed=body.speed, paused=body.manual_clock, revision=0)
    db.add(clock)
    db.flush()
    if catalog.survival is not None:
        from app.weather.persistence import save_weather
        save_weather(db, world, 0)
    if catalog.npc is not None:
        from app.npc.service import initialize_camps
        initialize_camps(db,world,catalog)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                          result={"world": world_view(world, False, body.speed).model_dump(mode="json")})
