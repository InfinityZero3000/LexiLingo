"""
Redis Client Module

Provides async Redis client singleton with connection pooling.
Used for token blacklist, caching, and session management.
"""

import logging
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Optional
import redis.asyncio as redis

from app.core.config import settings

logger = logging.getLogger(__name__)

_CREDENTIALS_IN_URL = re.compile(r"//[^@/]*@")


def _redact_url(url: str) -> str:
    """Strip embedded user:password from a connection URL before logging."""
    return _CREDENTIALS_IN_URL.sub("//***@", url)


class RedisClient:
    """
    Async Redis client singleton with connection pooling.
    
    Usage:
        # Connect on app startup
        await RedisClient.connect()
        
        # Get client instance
        client = await RedisClient.get_instance()
        await client.set("key", "value")
        
        # Close on app shutdown
        await RedisClient.close()
    """
    
    _instance: Optional[redis.Redis] = None
    _connected: bool = False
    # Redis may come up after the API (compose start order, a reload, a restart): a failed
    # connect is retried from get_instance instead of staying down until the next boot.
    _retry_at: Optional[float] = None
    _RETRY_SECONDS = 10.0
    
    _VALID_SCHEMES = ("redis://", "rediss://", "unix://")

    @classmethod
    async def connect(cls) -> None:
        """Initialize Redis connection pool."""
        if cls._instance is not None:
            logger.warning("Redis already connected")
            return

        url = settings.REDIS_URL or ""
        if not any(url.startswith(s) for s in cls._VALID_SCHEMES):
            logger.warning(
                "REDIS_URL not configured or has an invalid scheme — Redis disabled. "
                "Token blacklist and caching will be skipped."
            )
            cls._connected = False
            return

        try:
            cls._instance = redis.from_url(
                url,
                password=settings.REDIS_PASSWORD,
                encoding="utf-8",
                decode_responses=True,
                # A slow Redis must cost a request milliseconds, not hold its DB connection
                # and worker for the OS default (minutes).
                socket_timeout=settings.REDIS_SOCKET_TIMEOUT,
                socket_connect_timeout=settings.REDIS_SOCKET_TIMEOUT,
            )
            # Test connection
            await cls._instance.ping()
            cls._connected = True
            cls._retry_at = None
            logger.info(f"Redis connected: {_redact_url(url)}")
        except redis.ConnectionError as e:
            logger.warning(f"Redis connection failed: {e}. Token blacklist will be disabled.")
            cls._instance = None
            cls._connected = False
            cls._retry_at = time.monotonic() + cls._RETRY_SECONDS
        except Exception as e:
            logger.warning(f"Redis unavailable: {e}. Token blacklist will be disabled.")
            cls._instance = None
            cls._connected = False
            cls._retry_at = time.monotonic() + cls._RETRY_SECONDS
    
    @classmethod
    async def get_instance(cls) -> Optional[redis.Redis]:
        """
        Get Redis client instance.
        
        Returns:
            Redis client or None if not connected
        """
        if not cls._connected and cls._retry_at is not None and time.monotonic() >= cls._retry_at:
            cls._retry_at = None
            await cls.connect()
        return cls._instance if cls._connected else None
    
    @classmethod
    async def close(cls) -> None:
        """Close Redis connection."""
        if cls._instance is not None:
            try:
                await cls._instance.close()
                logger.info("Redis connection closed")
            except Exception as e:
                logger.error(f"Error closing Redis: {e}")
            finally:
                cls._instance = None
                cls._connected = False
    
    @classmethod
    def is_connected(cls) -> bool:
        """Check if Redis is connected."""
        return cls._connected


# Convenience function for FastAPI dependency injection
async def get_redis() -> Optional[redis.Redis]:
    """Get Redis client (for use as FastAPI dependency).

    Does NOT connect lazily — RedisClient.connect() is called once by the
    FastAPI lifespan at process startup. A process that never runs that
    lifespan (a Celery worker) must call RedisClient.connect() itself before
    its first use; see app.tasks.event_worker for that bootstrap. Making
    this getter auto-connect would mean any caller — including a route
    handler under test with no Redis mocked — silently opens a real
    connection on first use, which is worse than a clear None.
    """
    return await RedisClient.get_instance()


@asynccontextmanager
async def redis_for_task_run() -> AsyncIterator[None]:
    """Give one Celery task run (one asyncio.run, one event loop) its own Redis client.

    The worker never runs the API lifespan, so RedisClient is not connected there, and a client
    made on an earlier run's loop cannot be reused on this one. Celery tasks only: it closes the
    singleton on the way out. Without this, QuotaManager in the
    prefetch tasks logged "Redis unavailable" and newsapi/podcastindex usage went uncounted.
    """
    if RedisClient.is_connected():
        # Left by an earlier run: bound to a loop asyncio.run has already closed.
        await RedisClient.close()
    await RedisClient.connect()
    try:
        yield
    finally:
        # asyncio.run closes this loop on return; a client kept in the singleton would make the
        # next task run fail with "Event loop is closed" (same rule as event_worker._run).
        await RedisClient.close()
