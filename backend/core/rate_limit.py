from collections import OrderedDict
from time import monotonic


class TokenBucket:
    """One bucket per authenticated key or client address on the API event loop."""

    def __init__(self, burst: int, per_minute: int):
        self.capacity = burst
        self.rate = per_minute / 60
        self.clients = OrderedDict()

    def allow(self, client: str) -> bool:
        now = monotonic()
        tokens, last = self.clients.pop(client, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.rate)
        allowed = tokens >= 1
        self.clients[client] = (tokens - int(allowed), now)
        if len(self.clients) > 10000:
            self.clients.popitem(last=False)
        return allowed
