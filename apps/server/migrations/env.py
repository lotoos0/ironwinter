from alembic import context
from app.database import Base, engine
from app import models  # noqa: F401
from app.worlds import models as world_models  # noqa: F401
from app.cities import models as city_models  # noqa: F401
from app.simulation import models as simulation_models  # noqa: F401
from app.admin import models as admin_models  # noqa: F401
from app.economy import models as economy_models  # noqa: F401
from app.weather import models as weather_models  # noqa: F401
from app.military import models as military_models  # noqa: F401
from app.combat import models as combat_models  # noqa: F401
from app.exploration import models as exploration_models  # noqa: F401
from app.exploration import missions as mission_models  # noqa: F401
from app.npc import models as npc_models  # noqa: F401
from app.npc import raids as raid_models  # noqa: F401
from app.npc import boss_models  # noqa: F401
from app.outposts import models as outpost_models  # noqa: F401
from app.commanders import models as commander_models  # noqa: F401
from app.market import models as market_models  # noqa: F401
from app.logistics import models as logistics_models  # noqa: F401
from app.logistics import supply_models  # noqa: F401
from app.diplomacy import supply_models as supply_permit_models  # noqa: F401
from app.diplomacy import protection_models  # noqa: F401
from app.diplomacy import models as diplomacy_models  # noqa: F401
from app.diplomacy import reinforcement_models  # noqa: F401
from app.diplomacy import reinforcement_raid_models  # noqa: F401
from app.diplomacy import coalition_city_models  # noqa: F401
from app.diplomacy import escort_models  # noqa: F401
from app.diplomacy import alliance_models  # noqa: F401
from app.communication import models as communication_models  # noqa: F401
from app import quests  # noqa: F401
from app import standings  # noqa: F401

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
