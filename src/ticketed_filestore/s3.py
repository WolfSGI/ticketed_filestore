import io
import obstore
from obstore.store import ObjectStore
from typing import BinaryIO, Iterator
from .meta import Storage, UUIDFormat, is_name


class S3File(io.RawIOBase):
    """An object of a bucket. Each read is a request, for these bytes only.
    """

    def __init__(self, bucket: ObjectStore, uri: str):
        self.bucket = bucket
        self.uri = uri
        self.size = obstore.head(bucket, uri)['size']
        self.position = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.position

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        start = {
            io.SEEK_SET: 0,
            io.SEEK_CUR: self.position,
            io.SEEK_END: self.size,
        }[whence]
        self.position = max(0, start + offset)
        return self.position

    def readinto(self, buffer) -> int:
        length = min(len(buffer), self.size - self.position)
        if length <= 0:
            return 0
        buffer[:length] = memoryview(obstore.get_range(
            self.bucket, self.uri, start=self.position, length=length))
        self.position += length
        return length


class S3Storage(Storage):
    """Files in a bucket of Amazon S3, or of a service with the same API.

    The namespace starts the name of the objects: several storages can share
    a bucket.
    """

    # What a request asks for, at least.
    buffer_size: int = 1024 * 1024

    def __init__(
            self, namespace: str, bucket: ObjectStore,
            algorithm: str = 'sha256', infos=None,
            ticket_format=UUIDFormat()
    ):
        super().__init__(namespace, algorithm, infos, ticket_format)
        self.bucket = bucket

    def to_uri(self, ticket: str) -> str:
        """Resolves a ticket into the name of its object.
        If the ticket is malformed, a FileNotFoundError is raised.
        """
        self.check_ticket(ticket)
        return f'{self.namespace}/{ticket}'

    def is_valid(self, ticket: str) -> bool:
        return super().is_valid(ticket) and all(
            map(is_name, ticket.split('/')))

    def write(self, ticket: str, blocks: Iterator[bytes]) -> None:
        uri = self.to_uri(ticket)
        # Two simultaneous writes under the same ticket are not seen. S3 can
        # refuse the second one, but obstore then needs the whole file in
        # memory, and some servers ignore it and overwrite the file.
        if ticket in self:
            raise FileExistsError(f'File {ticket} already exists.')
        # Not `put`, that refuses blocks read by obstore, from another bucket.
        # After an error, the writer cancels what was sent.
        with obstore.open_writer(self.bucket, uri) as target:
            for block in blocks:
                target.write(block)

    def open(self, ticket: str) -> BinaryIO:
        return io.BufferedReader(
            S3File(self.bucket, self.to_uri(ticket)), self.buffer_size)

    def stream(self, ticket: str, chunk: int = 65536) -> Iterator[bytes]:
        """The same, with a single request.
        """
        content = obstore.get(self.bucket, self.to_uri(ticket))
        return map(bytes, content.stream(min_chunk_size=chunk))

    def remove(self, ticket: str) -> None:
        # S3 doesn't tell that there was nothing to delete.
        if ticket not in self:
            raise FileNotFoundError(f'Unknown file {ticket}.')
        obstore.delete(self.bucket, self.to_uri(ticket))

    def __contains__(self, ticket: str) -> bool:
        try:
            obstore.head(self.bucket, self.to_uri(ticket))
        except FileNotFoundError:
            return False
        return True

    def __iter__(self) -> Iterator[str]:
        prefix = f'{self.namespace}/'
        for objects in obstore.list(self.bucket, prefix):
            for item in objects:
                ticket = item['path'].removeprefix(prefix)
                if self.is_valid(ticket):
                    yield ticket
