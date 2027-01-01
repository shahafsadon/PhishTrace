"""Optional shared cache for the public statistics response only."""

import asyncio
import os
from pathlib import Path
from uuid import uuid4

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from .schemas import ScanStats

CACHE_ERRORS = (RedisError, OSError, ValueError)

# A scan commit deletes the key, including any pending fill token. Only the
# original reader may replace its token, even if another reader has since won.
PUBLISH = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
end
return 0
"""


class StatsCache:
    key = "phishtrace:stats:v1"

    def __init__(self) -> None:
        self.client: Redis | None = None
        self.host = os.getenv("CACHE_HOST", "")
        if not self.host:
            return
        self.ttl = int(os.getenv("CACHE_TTL", "30"))
        if not 1 <= self.ttl <= 300:
            raise ValueError("CACHE_TTL must be between 1 and 300 seconds.")
        options = dict(
            host=self.host, port=int(os.getenv("CACHE_PORT", "6379")),
            socket_connect_timeout=0.2, socket_timeout=0.1, max_connections=4,
            retry=Retry(NoBackoff(), 0), decode_responses=True, protocol=2,
        )
        if self.host in {"valkey", "localhost", "127.0.0.1"}:
            self.client = Redis(**options)
        else:
            # Never downgrade a remote endpoint to plaintext or anonymous access.
            try:
                password = Path(os.environ["CACHE_PASSWORD_FILE"]).read_text().strip()
            except (KeyError, OSError, UnicodeError):
                return
            if password and os.getenv("CACHE_USER"):
                self.client = Redis(
                    **options, ssl=True, ssl_check_hostname=True, ssl_cert_reqs="required",
                    username=os.environ["CACHE_USER"], password=password,
                )

    async def lookup(self) -> tuple[str, ScanStats | None, str | None]:
        """Return a hit or reserve a miss before starting the database query."""
        if self.client is None:
            return ("unavailable" if self.host else "disabled"), None, None
        try:
            async with asyncio.timeout(0.35):
                value = await self.client.get(self.key)
                if value is None:
                    # The short reservation bounds an abandoned fill. Only the
                    # published result gets the full statistics TTL.
                    token = "pending:" + uuid4().hex
                    reserved = await self.client.set(self.key, token, nx=True, ex=5)
                    return "miss", None, token if reserved else None
                if value.startswith("pending:"):
                    # Prefer an independent database read over waiting for another host.
                    return "miss", None, None
                return "hit", ScanStats.model_validate_json(value), None
        except CACHE_ERRORS:
            return "unavailable", None, None

    async def publish(self, token: str, stats: ScanStats) -> bool:
        try:
            async with asyncio.timeout(0.35):
                return bool(await self.client.eval(
                    PUBLISH, 1, self.key, token, stats.model_dump_json(), self.ttl,
                ))
        except CACHE_ERRORS:
            return False

    async def invalidate(self) -> bool:
        if self.client is None:
            return not self.host
        try:
            async with asyncio.timeout(0.35):
                await self.client.delete(self.key)
                return True
        except CACHE_ERRORS:
            return False

    async def close(self) -> None:
        if self.client is not None:
            await self.client.aclose()
