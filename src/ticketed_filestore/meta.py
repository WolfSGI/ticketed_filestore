import enum
import hashlib
import re
import uuid
from abc import ABC, abstractmethod
from typing import (
    Any, BinaryIO, Iterable, Iterator, Mapping, MutableMapping, NamedTuple,
    Protocol)


ChecksumAlgorithm = enum.Enum(
    'Algorithm', {
        name: getattr(hashlib, name)
        for name in hashlib.algorithms_guaranteed
        if not name.startswith('shake_')  # their digest has no fixed length.
    }
)

UUID = re.compile(
    "[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")


class TicketFormat(Protocol):

    def generate(self) -> str:
        """Makes a new and unique ticket."""

    def verify(self, ticket: str) -> bool:
        """Tells if this can be a ticket. It may come from a visitor."""


class UUIDFormat:

    def generate(self) -> str:
        return str(uuid.uuid4())

    def verify(self, ticket: str) -> bool:
        return UUID.fullmatch(ticket) is not None


def is_name(text: str) -> bool:
    """Tells if this is a single part of a path."""
    return text not in ('', '.', '..') and not set(text) & set('/\\\0')


class FileInfo(NamedTuple):
    ticket: str
    namespace: str
    size: int
    checksums: dict[str, str]
    metadata: dict[str, Any]


class Storage(ABC):
    """Files, that are found back by their ticket.

    The namespace keeps apart the files of several storages, that are in the
    same place.

    `infos` keeps what `store` returns, by ticket: a dict, a database that is
    used like one, or a `JSONInfos`. Without it, this is up to the caller.
    """

    namespace: str
    checksum_algorithm: ChecksumAlgorithm

    def __init__(
            self, namespace: str, algorithm: str = 'sha256',
            infos: MutableMapping[str, dict[str, Any]] | None = None,
            ticket_format: TicketFormat = UUIDFormat()
    ):
        # It becomes a part of a path, and may come from a visitor.
        if not is_name(namespace):
            raise ValueError(f'Invalid namespace: `{namespace}`.')
        self.namespace = namespace
        self.infos = infos
        self.ticket_format = ticket_format
        try:
            self.checksum_algorithm = ChecksumAlgorithm[algorithm]
        except KeyError:
            raise LookupError(f'Unknown algorithm: `{algorithm}`.')

    @abstractmethod
    def write(self, ticket: str, blocks: Iterator[bytes]) -> None:
        """Writes a new file.
        If the ticket is already used, a FileExistsError is raised.
        If the iterator raises an error, nothing is kept.
        """

    @abstractmethod
    def open(self, ticket: str) -> BinaryIO:
        """Opens a file, to read it from any position. The caller closes it.
        If the ticket is unknown, a FileNotFoundError is raised.
        """

    @abstractmethod
    def remove(self, ticket: str) -> None:
        """Removes a file, but not its information: see `delete`.
        If the ticket is unknown, a FileNotFoundError is raised.
        """

    @abstractmethod
    def __contains__(self, ticket: str) -> bool:
        """Tells if there is a file for the ticket.
        """

    @abstractmethod
    def __iter__(self) -> Iterator[str]:
        """Iterates over the tickets of the namespace, in any order.
        A file that is being written is not there yet.
        """

    def new_ticket(self) -> str:
        """Generates a new and unique ticket.
        """
        return self.ticket_format.generate()

    def is_valid(self, ticket: str) -> bool:
        """The format accepts the ticket, and so does the storage.
        """
        return self.ticket_format.verify(ticket)

    def check_ticket(self, ticket: str) -> None:
        """Nothing can be stored under an invalid ticket: it is unknown.
        """
        if not self.is_valid(ticket):
            raise FileNotFoundError('Invalid ticket format.')

    @staticmethod
    def file_iterator(file_: BinaryIO, chunk: int = 65536) -> Iterator[bytes]:
        return iter(lambda: file_.read(chunk), b'')

    def store(
            self,
            data: BinaryIO | Iterable[bytes],
            ticket: str | None = None,
            metadata: Mapping[str, Any] | None = None
    ) -> FileInfo:
        """Stores the data under the given ticket, or under a new one.
        If its information can't be kept, neither is the file.
        """
        if ticket is None:
            ticket = self.new_ticket()
        if hasattr(data, 'read'):
            data = self.file_iterator(data)
        size = 0
        fhash = self.checksum_algorithm.value()

        def measure():
            nonlocal size
            for block in data:
                size += len(block)
                fhash.update(block)
                yield block

        self.write(ticket, measure())
        info = FileInfo(
            ticket=ticket,
            namespace=self.namespace,
            size=size,
            checksums={fhash.name: fhash.hexdigest()},
            metadata=dict(metadata or {}),
        )
        if self.infos is not None:
            try:
                self.infos[ticket] = info._asdict()
            except BaseException:
                self.remove(ticket)
                raise
        return info

    def info(self, ticket: str) -> FileInfo:
        """Gives again what `store` returned.
        If nothing is known, a FileNotFoundError is raised.
        """
        try:
            return FileInfo(**self.infos[ticket])
        except KeyError:
            raise FileNotFoundError(f'Unknown file {ticket}.')

    def delete(self, ticket: str) -> None:
        """Deletes a file and its information.
        If the ticket is unknown, a FileNotFoundError is raised.
        """
        # The file is the last: after a failure, `delete` can be called again.
        if self.infos is not None and ticket in self.infos:
            del self.infos[ticket]
        self.remove(ticket)

    def stream(self, ticket: str, chunk: int = 65536) -> Iterator[bytes]:
        """Iterates over the content of a file, and closes it at the end.
        An unknown ticket is an error at once, not at the first block.
        """
        def read():
            with file_:
                yield from self.file_iterator(file_, chunk)

        file_ = self.open(ticket)
        return read()
