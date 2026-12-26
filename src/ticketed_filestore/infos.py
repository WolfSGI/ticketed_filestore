import orjson
from typing import Any, Iterator
from .meta import Storage


class JSONInfos:
    """The information of the files, each in a JSON file of another storage.

    That storage has the same namespace and tickets, but another place.
    """

    def __init__(self, storage: Storage):
        self.storage = storage

    def __setitem__(self, ticket: str, info: dict[str, Any]) -> None:
        content = orjson.dumps(info, option=orjson.OPT_INDENT_2)
        self.storage.store([content], ticket)

    def __getitem__(self, ticket: str) -> dict[str, Any]:
        return orjson.loads(b''.join(self.storage.stream(ticket)))

    def __delitem__(self, ticket: str) -> None:
        self.storage.delete(ticket)

    def __contains__(self, ticket: str) -> bool:
        return ticket in self.storage

    def __iter__(self) -> Iterator[str]:
        return iter(self.storage)
