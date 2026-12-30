"""
Token Blacklist Service

Redis-backed token blacklist for secure logout functionality.
Blacklisted tokens are automatically expired based on their remaining TTL.
"""

import hashlib
import logging
from datetime import datetime, timezone
from typing import Optional

from app.core.redis import RedisClient
from app.core.config import settings

logger = logging.getLogger(__name__)


class TokenBlacklist:
    """
    Token blacklist service using Redis.
    
    Provides methods to:
    - Add tokens to blacklist (on logout)
    - Check if token is blacklisted (on each request)
    
    Tokens are stored with TTL matching their expiration time,
    so they automatically clean up after expiring.
    """
    
    PREFIX = "blacklist:token:"
    
    @classmethod
    async def add(
        cls,
        token: str,
        expires_at: Optional[datetime] = None,
        user_id: Optional[str] = None
    ) -> bool:
        """
        Add token to blacklist.
        
        Args:
            token: The JWT token to blacklist
            expires_at: Token expiration time (to calculate TTL)
            user_id: Optional user ID for logging
            
        Returns:
            True if successfully blacklisted, False otherwise
        """
        redis_client = await RedisClient.get_instance()
        
        if redis_client is None:
            logger.warning("Redis not available - token blacklist disabled")
            return False
        
        try:
            # Calculate TTL - either from token expiry or config default
            if expires_at:
                ttl_seconds = int((expires_at - datetime.now(timezone.utc)).total_seconds())
                # Add buffer to ensure blacklist outlives token
                ttl_seconds = max(ttl_seconds + 60, 60)
            else:
                ttl_seconds = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
            
            # Store with metadata
            value = user_id or "unknown"
            for token_key in cls._keys(token):
                await redis_client.setex(token_key, ttl_seconds, value)
            
            logger.info(f"Token blacklisted for user {user_id} (TTL: {ttl_seconds}s)")
            return True
            
        except Exception as e:
            logger.error(f"Failed to blacklist token: {e}")
            return False
    
    @classmethod
    async def is_blacklisted(cls, token: str) -> bool:
        """
        Check if token is blacklisted.
        
        Args:
            token: The JWT token to check
            
        Returns:
            True if blacklisted, False otherwise
        """
        redis_client = await RedisClient.get_instance()
        
        if redis_client is None:
            # If Redis not available, allow token (fail open)
            # In production, consider failing closed instead
            return False
        
        try:
            exists = await redis_client.exists(*cls._keys(token))
            return bool(exists)
            
        except Exception as e:
            logger.error(f"Failed to check blacklist: {e}")
            # Fail open on error (allow request)
            return False
    
    @classmethod
    async def remove(cls, token: str) -> bool:
        """
        Remove token from blacklist (rarely needed).
        
        Args:
            token: The JWT token to remove
            
        Returns:
            True if removed, False otherwise
        """
        redis_client = await RedisClient.get_instance()
        
        if redis_client is None:
            return False
        
        try:
            await redis_client.delete(*cls._keys(token))
            return True
        except Exception as e:
            logger.error(f"Failed to remove from blacklist: {e}")
            return False
    
    @classmethod
    def _keys(cls, token: str) -> tuple[str, str]:
        """The key of the signed part, then the one written before it (kept while both releases may run)."""
        # The signature's last character can be spelled more than one way, so it identifies nothing.
        # Must match ai-service api/core/auth_revocation.py::blacklist_keys.
        signed = token.rpartition(".")[0] or token
        return f"{cls.PREFIX}{hashlib.sha256(signed.encode()).hexdigest()}", f"{cls.PREFIX}{token[-32:]}"


class SessionCut:
    """Tells ai-service that tokens issued before this moment no longer count.

    The backend refuses them itself; ai-service validates access tokens without Postgres.
    The key outlives any access token issued before the cut.
    """

    PREFIX = "user:sessions-cut:"

    @classmethod
    async def publish(cls, user_id) -> bool:
        redis_client = await RedisClient.get_instance()
        if redis_client is None:
            logger.warning("Redis not available - session cut for %s not published", user_id)
            return False
        try:
            ttl = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60 + 300
            await redis_client.setex(
                f"{cls.PREFIX}{user_id}", ttl, str(int(datetime.now(timezone.utc).timestamp()))
            )
            return True
        except Exception as e:
            logger.error(f"Failed to publish session cut for {user_id}: {e}")
            return False


class InactiveUserFlag:
    """Tells ai-service that an account was deactivated.

    ai-service validates access tokens itself and must not read Postgres, so
    deactivation is published here, in the same Redis DB as the blacklist. The
    key outlives any access token issued before the change; after that the
    backend refuses to issue new ones.
    """

    PREFIX = "user:inactive:"

    @classmethod
    def _key(cls, user_id) -> str:
        return f"{cls.PREFIX}{user_id}"

    @classmethod
    async def sync(cls, user_id, is_active: bool) -> bool:
        redis_client = await RedisClient.get_instance()
        if redis_client is None:
            logger.warning("Redis not available - inactive flag for %s not published", user_id)
            return False
        try:
            if is_active:
                await redis_client.delete(cls._key(user_id))
            else:
                # Switching the account back on must not revive tokens issued before.
                await SessionCut.publish(user_id)
                ttl = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60 + 300
                await redis_client.setex(cls._key(user_id), ttl, "1")
            return True
        except Exception as e:
            logger.error(f"Failed to publish inactive flag for {user_id}: {e}")
            return False
