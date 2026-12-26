import json
from typing import Any
from .meta import Storage


class JSONInfos:
    """The information of the files, each in a JSON file of another storage.

    That storage has the same namespace and tickets, but another place.
    """

    def __init__(self, storage: Storage):
        self.storage = storage

    def __setitem__(self, ticket: str, info: dict[str, Any]) -> None:
        content = json.dumps(info, ensure_ascii=False, indent=2)
        self.storage.store([content.encode()], ticket)

    def __getitem__(self, ticket: str) -> dict[str, Any]:
        with self.storage.open(ticket) as file:
            return json.load(file)

    def __delitem__(self, ticket: str) -> None:
        self.storage.delete(ticket)

    def __contains__(self, ticket: str) -> bool:
        return ticket in self.storage
