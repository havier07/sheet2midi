"""Redis Streams via the Upstash REST command endpoint."""
import httpx

from backend.core.schemas import ProgressEvent

REDIS_ERRORS = (httpx.HTTPError, OSError, RuntimeError, KeyError, ValueError, TypeError)

# Integer stream IDs remain exact in EventSource and JavaScript. Neon supplies
# the per-job sequence when mirroring committed events. Standalone producers
# allocate the next ID in the same atomic script.
_APPEND = """
local last = redis.call('XREVRANGE', KEYS[1], '+', '-', 'COUNT', 1)
local prior = 0
if #last > 0 then prior = tonumber(string.match(last[1][1], '^%d+')) end
local seq = tonumber(ARGV[1])
if seq == 0 then seq = prior + 1 end
if seq > prior then
  redis.call('XADD', KEYS[1], seq .. '-0', 'event', ARGV[2])
  redis.call('EXPIRE', KEYS[1], ARGV[3])
end
return seq
"""


class RedisREST:
    def __init__(self, config, *, transport=None):
        self.url = config.upstash_redis_rest_url.rstrip("/")
        token = config.upstash_redis_rest_token.get_secret_value()
        self.client = httpx.Client(headers={"Authorization": f"Bearer {token}"},
                                   transport=transport, timeout=8)

    def command(self, *args):
        response = self.client.post(self.url, json=args)
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            raise RuntimeError("Upstash command rejected")
        return data["result"]

    def close(self):
        self.client.close()


class UpstashEventBus:
    poll_interval = 1.5

    def __init__(self, redis, ttl_hours=24):
        self.redis = redis
        self.ttl = ttl_hours * 3600

    @staticmethod
    def _key(jid):
        return f"s2m:events:{jid}"

    def publish(self, event: ProgressEvent) -> int:
        return int(self.redis.command("EVAL", _APPEND, 1, self._key(event.job_id),
                                      event.seq_id or 0, event.model_dump_json(), self.ttl))

    @staticmethod
    def _decode(row):
        stream_id, fields = row
        seq = int(stream_id.split("-")[0])
        return ProgressEvent.model_validate_json(fields[1]).model_copy(update={"seq_id": seq})

    def read(self, job_id: str, after_id: int = 0, limit: int = 100) -> list[ProgressEvent]:
        if after_id < 0 or limit < 1:
            raise ValueError("Invalid event cursor or limit")
        rows = self.redis.command("XRANGE", self._key(job_id), f"{after_id + 1}-0", "+", "COUNT", limit)
        return [self._decode(row) for row in rows]

    def latest(self, job_id: str) -> ProgressEvent | None:
        rows = self.redis.command("XREVRANGE", self._key(job_id), "+", "-", "COUNT", 1)
        return self._decode(rows[0]) if rows else None
