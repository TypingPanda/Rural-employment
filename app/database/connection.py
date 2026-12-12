from sqlalchemy import create_engine
from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)                    # read/write
readonly_engine = create_engine(settings.readonly_database_url, pool_pre_ping=True)  # search_jobs only
