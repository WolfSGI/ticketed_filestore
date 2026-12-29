import re
from io import BytesIO
from redis import Redis
from typing import BinaryIO, Iterator
from .meta import Storage, UUIDFormat


class RedisStorage(Storage):
    """Files in Redis, that expire after `ttl` seconds, or never without it.

    They are in its memory, and are read or written as a whole.
    """

    def __init__(
            self, namespace: str, redis: Redis, ttl: int | None = None,
            algorithm: str = 'sha256', infos=None, prefix: str = 'data',
            ticket_format=UUIDFormat()
    ):
        super().__init__(namespace, algorithm, infos, ticket_format)
        self.redis = redis
        self.ttl = ttl
        self.prefix = prefix

    def to_uri(self, ticket: str) -> str:
        self.check_ticket(ticket)
        return f'{self.prefix}:{self.namespace}:{ticket}'

    def is_valid(self, ticket: str) -> bool:
        # `b:c` in the namespace `a` would be `c` in `a:b`.
        return super().is_valid(ticket) and ':' not in ticket

    def write(self, ticket: str, blocks: Iterator[bytes]) -> None:
        if not self.redis.set(
                self.to_uri(ticket), b''.join(blocks), ex=self.ttl, nx=True):
            raise FileExistsError(f'File {ticket} already exists.')

    def open(self, ticket: str) -> BinaryIO:
        content = self.redis.get(self.to_uri(ticket))
        if content is None:
            raise FileNotFoundError(f'Unknown file {ticket}.')
        return BytesIO(content)

    def remove(self, ticket: str) -> None:
        if not self.redis.delete(self.to_uri(ticket)):
            raise FileNotFoundError(f'Unknown file {ticket}.')

    def __contains__(self, ticket: str) -> bool:
        try:
            return bool(self.redis.exists(self.to_uri(ticket)))
        except FileNotFoundError:
            return False

    def __iter__(self) -> Iterator[str]:
        start = f'{self.prefix}:{self.namespace}:'
        # `*` or `[` can be a part of the namespace.
        pattern = re.sub(r'([*?\[\]\\])', r'\\\1', start)
        for key in self.redis.scan_iter(f'{pattern}*'):
            ticket = key.decode().removeprefix(start)
            if self.is_valid(ticket):
                yield ticket
