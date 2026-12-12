"""Durable mission queue; each next tile is a transactional simulation boundary."""
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.combat import models as battle_models  # noqa: F401 - register foreign-key targets in standalone workers
from app.npc import boss_models  # noqa: F401 - register reward foreign-key targets
from app.outposts import models as outpost_models  # noqa: F401 - register physical destination
from app.logistics import supply_models  # noqa: F401 - register physical recipient links
from app.diplomacy import supply_models as supply_permit_models  # noqa: F401 - scoped friendly consent
from app.diplomacy import attack_models  # noqa: F401 - native accepted-order owner references
from app.diplomacy import interception_models  # noqa: F401 - native intercepted mission provenance
from app.diplomacy import patrol_models  # noqa: F401 - durable bounded patrol state
from app.diplomacy import interception_battles  # noqa: F401 - actual owned field reports


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "army_id", "city_id", "account_id"],
                             ["armies.world_id", "armies.id", "armies.city_id", "armies.account_id"]),
        ForeignKeyConstraint(["world_id","camp_id"],["npc_camps.world_id","npc_camps.id"]),
        ForeignKeyConstraint(["world_id","battle_id"],["battles.world_id","battles.id"]),
        ForeignKeyConstraint(["world_id","boss_reward_id"],["boss_rewards.world_id","boss_rewards.id"]),
        ForeignKeyConstraint(["world_id","outpost_id"],["outposts.world_id","outposts.id"]),
        CheckConstraint("kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade','market_delivery','field_supply','city_attack','intercept','reinforce','escort') AND status IN ('outbound','returning','completed')", name="mission_state"),
        CheckConstraint("personnel BETWEEN 0 AND 10 AND lost_personnel BETWEEN 0 AND 10", name="mission_personnel"),
        CheckConstraint("jsonb_typeof(equipment_cargo) = 'object'", name="mission_equipment_cargo"),
        CheckConstraint("started_us >= 0 AND settled_us >= started_us AND due_us >= settled_us AND step >= 0", name="mission_time"),
        UniqueConstraint("world_id", "id", "city_id", "account_id", "kind", name="uq_mission_owner_kind"),
        UniqueConstraint('world_id', 'id', 'city_id', 'account_id', 'army_id', 'catalog_id', 'kind', 'started_us',
            'plan_hash', name='uq_mission_interception_scope'),
        Index("ix_missions_due", "world_id", "status", "due_us", "id"),
        Index("ix_missions_city", "world_id", "city_id", "started_us", "id"),
        Index("ix_mission_army_active", "world_id", "army_id", unique=True,
              postgresql_where=text("status <> 'completed'")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    army_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64), ForeignKey("catalog_versions.id"))
    kind: Mapped[Literal["scout","expedition","boss_claim","outpost_found","outpost_supply","outpost_collect","outpost_upgrade","market_delivery","field_supply","city_attack","intercept","reinforce","escort"]] = mapped_column(String(16))
    status: Mapped[Literal["outbound", "returning", "completed"]] = mapped_column(String(16))
    started_us: Mapped[int] = mapped_column(BigInteger)
    settled_us: Mapped[int] = mapped_column(BigInteger)
    due_us: Mapped[int] = mapped_column(BigInteger)
    step: Mapped[int]
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB)
    plan_hash: Mapped[str] = mapped_column(String(64))
    supplies: Mapped[dict[str, int]] = mapped_column(JSONB)
    returned: Mapped[dict[str, int]] = mapped_column(JSONB)
    camp_id: Mapped[UUID | None]
    battle_id: Mapped[UUID | None]
    boss_reward_id: Mapped[UUID | None]
    loot: Mapped[dict[str,int]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    delivered: Mapped[dict[str,int]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    provisions: Mapped[dict[str,Any]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    outcome: Mapped[str] = mapped_column(String(32),default="",server_default="")
    recall_requested_us: Mapped[int | None] = mapped_column(BigInteger)
    recalled_us: Mapped[int | None] = mapped_column(BigInteger)
    return_plan: Mapped[dict[str, Any]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    return_plan_hash: Mapped[str | None] = mapped_column(String(64))
    outpost_id: Mapped[UUID | None]
    personnel: Mapped[int] = mapped_column(default=0,server_default="0")
    lost_personnel: Mapped[int] = mapped_column(default=0,server_default="0")
    operation: Mapped[dict[str,Any]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    cargo_reason: Mapped[str] = mapped_column(String(32),default="expedition_loot",server_default="expedition_loot")
    equipment_cargo: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
