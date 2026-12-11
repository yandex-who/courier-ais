from functools import lru_cache
import redis.asyncio as aioredis
from common import config


@lru_cache(maxsize=1)
def get_async_redis() -> aioredis.Redis:
    return aioredis.Redis.from_url(config.REDIS_URL, decode_responses=True, socket_connect_timeout=1)
