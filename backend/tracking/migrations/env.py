from app.models import Base
from common.alembic_env import run_migrations

run_migrations(metadata=Base.metadata, schema="tracking")
