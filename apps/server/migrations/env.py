from alembic import context
from app.database import Base, engine
from app import models  # noqa: F401
from app.worlds import models as world_models  # noqa: F401
from app.cities import models as city_models  # noqa: F401
from app.simulation import models as simulation_models  # noqa: F401
from app.admin import models as admin_models  # noqa: F401

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
