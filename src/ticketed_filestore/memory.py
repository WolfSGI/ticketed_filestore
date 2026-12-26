from io import BytesIO
from typing import BinaryIO, Iterator
from .meta import Storage


class MemoryStorage(Storage):

    def __init__(
            self, namespace: str, algorithm: str = 'sha256', infos=None):
        super().__init__(namespace, algorithm, infos)
        self._store = {}

    def write(self, ticket: str, blocks: Iterator[bytes]) -> None:
        if ticket in self._store:
            raise FileExistsError(f'File {ticket} already exists.')
        self._store[ticket] = b''.join(blocks)

    def open(self, ticket: str) -> BinaryIO:
        if ticket not in self._store:
            raise FileNotFoundError(f'Unknown file {ticket}.')
        return BytesIO(self._store[ticket])

    def remove(self, ticket: str) -> None:
        if ticket not in self._store:
            raise FileNotFoundError(f'Unknown file {ticket}.')
        del self._store[ticket]

    def __contains__(self, ticket: str) -> bool:
        return ticket in self._store

    def __iter__(self) -> Iterator[str]:
        return iter(list(self._store))
