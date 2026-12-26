from abc import abstractmethod
from typing import BinaryIO, Iterator
from pathlib import Path
from .meta import UUID, Storage, check_ticket


class FilesystemStorage(Storage):

    def __init__(
            self, namespace: str, root: Path, algorithm: str = 'sha256',
            infos=None
    ):
        super().__init__(namespace, algorithm, infos)
        self.root = root

    @abstractmethod
    def to_uri(self, ticket: str) -> Path:
        """Resolves a ticket into the path of its file.
        If the ticket is malformed, a FileNotFoundError is raised.
        """

    def write(self, ticket: str, blocks: Iterator[bytes]) -> None:
        path = self.to_uri(ticket)
        path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        # The file has its name once it is complete. Until then, 'x' refuses
        # another one with the same ticket.
        part = path.with_name(f'{path.name}.part')
        target = part.open('xb')
        try:
            with target:
                if path.exists():
                    raise FileExistsError(f'File {ticket} already exists.')
                target.writelines(blocks)
            part.rename(path)
        except BaseException:
            part.unlink()
            raise

    def open(self, ticket: str) -> BinaryIO:
        return self.to_uri(ticket).open('rb')

    def remove(self, ticket: str) -> None:
        self.to_uri(ticket).unlink()

    def __contains__(self, ticket: str) -> bool:
        try:
            return self.to_uri(ticket).exists()
        except FileNotFoundError:
            return False


class FlatStorage(FilesystemStorage):

    def to_uri(self, ticket: str) -> Path:
        check_ticket(ticket)
        return self.root / self.namespace / ticket

    def __iter__(self) -> Iterator[str]:
        for path in (self.root / self.namespace).glob('*'):
            if UUID.fullmatch(path.name):
                yield path.name


class BushyStorage(FilesystemStorage):

    def to_uri(self, ticket: str) -> Path:
        check_ticket(ticket)
        return (
            self.root / self.namespace
            / ticket[0:4] / ticket[4:8] / ticket[9:]
        )

    def __iter__(self) -> Iterator[str]:
        for path in (self.root / self.namespace).glob('*/*/*'):
            first, second, end = path.parts[-3:]
            ticket = f'{first}{second}-{end}'
            if UUID.fullmatch(ticket):
                yield ticket
