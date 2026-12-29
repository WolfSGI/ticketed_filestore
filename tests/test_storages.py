"""What is expected from all the storages.

S3Storage is tested on the memory store of obstore, and on a real bucket if
TEST_S3_BUCKET has its name. obstore reads the usual variables: AWS_ENDPOINT_URL,
AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and AWS_ALLOW_HTTP=true for a local
server. The bucket must exist, and the tests leave their files in it.
"""
import io
import os
import uuid
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile

import pytest
from fakeredis import FakeServer, FakeStrictRedis
from obstore.store import MemoryStore, S3Store
from ticketed_filestore.fs import BushyStorage, FlatStorage
from ticketed_filestore.infos import JSONInfos
from ticketed_filestore.memory import MemoryStorage
from ticketed_filestore.meta import ChecksumAlgorithm
from ticketed_filestore.redis import RedisStorage
from ticketed_filestore.s3 import S3Storage


TICKET = '12345678-1234-4678-9234-567812345678'
NEIGHBOUR = '12345678-ffff-4fff-9fff-ffffffffffff'


@pytest.fixture(params=['flat', 'bushy', 'memory', 's3', 'bucket', 'redis'])
def storage(request, tmp_path):
    if request.param == 'flat':
        return FlatStorage('test', tmp_path / 'files')
    if request.param == 'bushy':
        return BushyStorage('test', tmp_path / 'files')
    if request.param == 'redis':
        return RedisStorage('test', FakeStrictRedis(server=FakeServer()))
    if request.param == 's3':
        return S3Storage('test', MemoryStore())
    if request.param == 'bucket':
        if 'TEST_S3_BUCKET' not in os.environ:
            pytest.skip('TEST_S3_BUCKET is not set.')
        # Its own namespace: the bucket keeps the files of the other tests.
        return S3Storage(
            str(uuid.uuid4()), S3Store(os.environ['TEST_S3_BUCKET']))
    return MemoryStorage('test')


def read(storage, ticket):
    return b''.join(storage.stream(ticket))


def test_read_several_times(storage):
    ticket = storage.store([b'some ', b'data']).ticket
    assert read(storage, ticket) == b'some data'
    assert read(storage, ticket) == b'some data'

    first, second = storage.stream(ticket), storage.stream(ticket)
    assert next(first) == next(second) == b'some data'


def test_used_ticket(storage):
    storage.store([b'first'], ticket=TICKET)
    with pytest.raises(FileExistsError):
        storage.store([b'second'], ticket=TICKET)
    assert read(storage, TICKET) == b'first'


def test_tickets_with_the_same_start(storage):
    storage.store([b'first'], ticket=TICKET)
    storage.store([b'second'], ticket=NEIGHBOUR)
    assert read(storage, TICKET) == b'first'
    assert read(storage, NEIGHBOUR) == b'second'


def test_store_again_after_delete(storage):
    storage.store([b'first'], ticket=TICKET)
    storage.delete(TICKET)
    assert TICKET not in storage
    storage.store([b'second'], ticket=TICKET)
    assert read(storage, TICKET) == b'second'


def test_interrupted_store(storage):
    def interrupted():
        yield b'some '
        raise ConnectionError

    with pytest.raises(ConnectionError):
        storage.store(interrupted(), ticket=TICKET)
    assert TICKET not in storage
    storage.store([b'some data'], ticket=TICKET)
    assert read(storage, TICKET) == b'some data'


def test_interrupted_large_store(storage):
    """Long enough for S3 to receive some parts before the error."""
    def interrupted():
        for _ in range(12):
            yield bytes(1024 * 1024)
        raise ConnectionError

    with pytest.raises(ConnectionError):
        storage.store(interrupted(), ticket=TICKET)
    assert TICKET not in storage


def test_metadata(storage):
    """Those of the application have any name: they are apart."""
    metadata = {'size': 'XL', 'ticket': 12, 'data': None}
    info = storage.store([b'data'], metadata=metadata)
    assert info.size == 4
    assert info.metadata == metadata
    assert info.metadata is not metadata
    assert storage.store([b'data']).metadata == {}


def test_open(storage):
    ticket = storage.store([b'0123456789\n', b'second line']).ticket
    with storage.open(ticket) as file:
        assert file.read(4) == b'0123'
        assert file.tell() == 4
        file.seek(2, io.SEEK_CUR)
        assert file.read(3) == b'678'
        assert file.seek(0, io.SEEK_END) == 22
        assert file.read(1) == b''
        file.seek(-4, io.SEEK_END)
        assert file.read() == b'line'
        file.seek(0)
        assert file.readlines() == [b'0123456789\n', b'second line']
        file.seek(50)
        assert file.read() == b''
    assert file.closed


def test_zip(storage):
    """A library that needs to seek can read the file where it is."""
    archive = BytesIO()
    with ZipFile(archive, 'w') as content:
        content.writestr('a.txt', b'content')
    archive.seek(0)
    ticket = storage.store(archive).ticket
    with storage.open(ticket) as file, ZipFile(file) as content:
        assert content.read('a.txt') == b'content'


def test_empty_file(storage):
    info = storage.store([])
    assert info.size == 0
    assert read(storage, info.ticket) == b''
    with storage.open(info.ticket) as file:
        assert file.read() == b''


def test_large_file(storage):
    content = os.urandom(3 * 1024 * 1024 + 5)
    ticket = storage.store(BytesIO(content)).ticket
    assert read(storage, ticket) == content
    with storage.open(ticket) as file:
        assert file.read() == content
    assert all(type(block) is bytes for block in storage.stream(ticket))


def test_unknown_ticket(storage):
    """At once, and not when the first block is read."""
    assert TICKET not in storage
    for method in storage.open, storage.stream, storage.delete:
        with pytest.raises(FileNotFoundError):
            method(TICKET)


def test_file_read_by_blocks(storage):
    class Source(BytesIO):
        sizes = []

        def read(self, size=-1):
            self.sizes.append(size)
            return super().read(size)

        def __next__(self):
            raise AssertionError('The file is read by lines.')

    source = Source(b'\n' * 200000)
    info = storage.store(source)
    assert info.size == 200000
    assert set(source.sizes) == {65536}
    assert not source.closed


@pytest.mark.parametrize('name', [a.name for a in ChecksumAlgorithm])
def test_algorithms(name):
    info = MemoryStorage('test', algorithm=name).store([b'data'])
    assert info.checksums[name]


@pytest.mark.parametrize(
    'storage', ['flat', 'bushy', 's3', 'bucket'], indirect=True)
@pytest.mark.parametrize('name', [
    '', '..', '../secret', '{tmp_path}/secret', 'secret',
    TICKET.upper().replace('1', 'A'), TICKET + '\n', TICKET + '/../secret',
])
def test_malformed_ticket(storage, tmp_path, name):
    """It is unknown, and never leads to another file."""
    ticket = name.format(tmp_path=tmp_path)
    secret = tmp_path / 'secret'
    secret.write_bytes(b'secret')

    assert ticket not in storage
    with pytest.raises(FileNotFoundError):
        storage.open(ticket)
    with pytest.raises(FileNotFoundError):
        storage.stream(ticket)
    with pytest.raises(FileNotFoundError):
        storage.delete(ticket)
    with pytest.raises(FileNotFoundError):
        storage.store([b'data'], ticket=ticket)
    assert secret.read_bytes() == b'secret'


@pytest.mark.parametrize('cls', [FlatStorage, BushyStorage])
def test_namespaces_on_disk(cls, tmp_path):
    first, second = cls('first', tmp_path), cls('second', tmp_path)
    first.store([b'data'], ticket=TICKET)
    assert TICKET not in second
    assert [path.name for path in tmp_path.iterdir()] == ['first']


def test_namespaces_in_a_bucket():
    bucket = MemoryStore()
    first, second = S3Storage('first', bucket), S3Storage('second', bucket)
    first.store([b'data'], ticket=TICKET)
    assert TICKET not in second
    second.store([b'other'], ticket=TICKET)
    assert read(first, TICKET) == b'data'


def test_s3_reads_only_what_is_asked(monkeypatch):
    import obstore

    asked = []

    def get_range(store, uri, *, start, length):
        asked.append((start, length))
        return original(store, uri, start=start, length=length)

    original = obstore.get_range
    monkeypatch.setattr(obstore, 'get_range', get_range)
    storage = S3Storage('test', MemoryStore())
    storage.buffer_size = 1000
    ticket = storage.store([bytes(100_000)]).ticket
    with storage.open(ticket) as file:
        file.seek(50_000)
        file.read(10)
        file.read(10)
    assert asked == [(50_000, 1000)]


@pytest.mark.parametrize('name', [
    '', '.', '..', '/', 'a/b', '../a', '/tmp', 'a\\b'])
@pytest.mark.parametrize('make', [
    lambda name: FlatStorage(name, Path('files')),
    lambda name: BushyStorage(name, Path('files')),
    lambda name: S3Storage(name, MemoryStore()),
])
def test_invalid_namespace(make, name):
    with pytest.raises(ValueError):
        make(name)


def test_iteration(storage):
    assert list(storage) == []
    tickets = {storage.store([b'data']).ticket for _ in range(20)}
    assert sorted(storage) == sorted(tickets)
    storage.delete(tickets.pop())
    assert set(storage) == tickets


def test_deletion_during_the_iteration(storage):
    for _ in range(20):
        storage.store([b'data'])
    for ticket in storage:
        storage.delete(ticket)
    assert list(storage) == []


def test_file_being_written(storage):
    """It has no ticket yet, and the ticket can't be taken."""
    def blocks():
        yield b'some '
        assert TICKET not in storage
        assert list(storage) == []
        with pytest.raises(FileNotFoundError):
            storage.open(TICKET)
        yield b'data'

    storage.store(blocks(), ticket=TICKET)
    assert list(storage) == [TICKET]
    assert read(storage, TICKET) == b'some data'


@pytest.mark.parametrize('storage', ['flat', 'bushy'], indirect=True)
def test_simultaneous_writes(storage):
    def blocks():
        yield b'first'
        with pytest.raises(FileExistsError):
            storage.store([b'second'], ticket=TICKET)

    storage.store(blocks(), ticket=TICKET)
    assert read(storage, TICKET) == b'first'


@pytest.mark.parametrize('storage', ['flat', 'bushy'], indirect=True)
def test_foreign_files(storage):
    ticket = storage.store([b'data']).ticket
    path = storage.to_uri(ticket)
    folders = [path.parent, *path.parent.parents]
    for folder in folders[:folders.index(storage.root) + 1]:
        (folder / '.DS_Store').write_bytes(b'')
        (folder / f'{TICKET}.part').write_bytes(b'')  # A killed process.
    assert list(storage) == [ticket]


def test_foreign_objects():
    bucket = MemoryStore()
    storage = S3Storage('test', bucket)
    ticket = storage.store([b'data']).ticket
    # A namespace can start like another one.
    S3Storage('test2', bucket).store([b'data'])
    for name in ('test/readme.txt', f'test/a/{TICKET}', TICKET):
        bucket.put(name, b'')
    assert list(storage) == [ticket]


def test_copy(storage):
    """From a storage of the same kind."""
    content = os.urandom(200_000)
    first = storage.store([content]).ticket
    second = storage.store(storage.stream(first)).ticket
    with storage.open(second) as file:
        third = storage.store(file).ticket
    assert read(storage, third) == content


def test_redis():
    redis = FakeStrictRedis(server=FakeServer())
    storage = RedisStorage('a', redis, ttl=60, infos=JSONInfos(
        RedisStorage('a', redis, ttl=60, prefix='infos')))
    info = storage.store([b'data'], metadata={'name': 'f'})
    for other in ('a:b', '*', 'ab', '[a]'):
        RedisStorage(other, redis).store([b'data'])
    assert list(storage) == [info.ticket] == list(storage.infos)
    assert len(list(RedisStorage('*', redis))) == 1
    assert storage.info(info.ticket) == info
    assert 0 < redis.ttl(storage.to_uri(info.ticket)) <= 60
    storage.delete(info.ticket)
    assert list(storage) == list(storage.infos) == []


@pytest.mark.parametrize('storage', ['redis'], indirect=True)
def test_simultaneous_writes_in_redis(storage):
    """The first one that is complete stays."""
    def blocks():
        yield b'first'
        storage.store([b'second'], ticket=TICKET)

    with pytest.raises(FileExistsError):
        storage.store(blocks(), ticket=TICKET)
    assert read(storage, TICKET) == b'second'
