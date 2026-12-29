"""Other tickets than UUIDs."""
import uuid

import pytest
from fakeredis import FakeServer, FakeStrictRedis
from obstore.store import MemoryStore
from ticketed_filestore.fs import BushyStorage, FlatStorage
from ticketed_filestore.infos import JSONInfos
from ticketed_filestore.memory import MemoryStorage
from ticketed_filestore.meta import UUIDFormat
from ticketed_filestore.redis import RedisStorage
from ticketed_filestore.s3 import S3Storage


class AnyFormat(UUIDFormat):

    def verify(self, ticket):
        return True


class Numbers:

    def __init__(self):
        self.last = 0

    def generate(self):
        self.last += 1
        return f'document-{self.last}'

    def verify(self, ticket):
        return ticket.startswith('document-')


def make(kind, root, ticket_format):
    return {
        'flat': lambda **kw: FlatStorage('test', root, **kw),
        'bushy': lambda **kw: BushyStorage('test', root, **kw),
        'memory': lambda **kw: MemoryStorage('test', **kw),
        's3': lambda **kw: S3Storage('test', MemoryStore(), **kw),
        'redis': lambda **kw: RedisStorage(
            'test', FakeStrictRedis(server=FakeServer()), **kw),
    }[kind](ticket_format=ticket_format)


@pytest.mark.parametrize('kind', ['flat', 'bushy', 'memory', 's3', 'redis'])
def test_format(tmp_path, kind):
    storage = make(kind, tmp_path, Numbers())
    tickets = [storage.store([b'data']).ticket for _ in range(2)]
    assert tickets == ['document-1', 'document-2']
    assert sorted(storage) == tickets
    assert b''.join(storage.stream('document-1')) == b'data'
    storage.delete('document-1')
    assert list(storage) == ['document-2']


@pytest.mark.parametrize('kind', ['flat', 'bushy', 's3', 'redis'])
def test_refused_by_the_format(tmp_path, kind):
    storage = make(kind, tmp_path, Numbers())
    ticket = str(uuid.uuid4())
    assert ticket not in storage
    with pytest.raises(FileNotFoundError):
        storage.store([b'data'], ticket=ticket)


def test_names_in_a_bucket():
    bucket = MemoryStore()
    storage = S3Storage(
        'files', bucket, ticket_format=AnyFormat(), infos=JSONInfos(
            S3Storage('infos', bucket, ticket_format=AnyFormat())))
    name = 'az: 1/doc/Übung.pdf'
    info = storage.store([b'data'], ticket=name)
    assert storage.info(name) == info
    assert list(storage) == list(storage.infos) == [name]
    assert b''.join(storage.stream(name)) == b'data'
    with pytest.raises(FileExistsError):
        storage.store([b'other'], ticket=name)
    # Without a name, `generate` gives one.
    uuid.UUID(storage.store([b'data']).ticket)


OUTSIDE = [
    '', '.', '..', '/', '/etc/passwd', '../secret', 'a/../../secret', 'a//b',
    './a', 'a/', 'a/.', 'a\\..\\secret', 'a\0b']


@pytest.mark.parametrize('kind, ticket', [
    *((kind, ticket) for kind in ('flat', 'bushy', 's3')
      for ticket in OUTSIDE),
    ('flat', 'a/b'), ('flat', 'a.part'), ('flat', 'C:a'),
    # BushyStorage cuts the ticket after 4, 8 and 9 characters.
    ('bushy', 'a/..b/..-/etc/passwd'), ('bushy', '12345678-..'),
    ('bushy', '12345678-'), ('bushy', '123456789'), ('bushy', 'short'),
    ('redis', 'a:b'),
])
def test_refused_by_the_storage(tmp_path, kind, ticket):
    """Whatever the format is."""
    storage = make(kind, tmp_path, AnyFormat())
    assert ticket not in storage
    for method in (storage.open, storage.stream, storage.delete,
                   lambda ticket: storage.store([b'data'], ticket=ticket)):
        with pytest.raises(FileNotFoundError):
            method(ticket)
    assert list(tmp_path.iterdir()) == []


def test_neighbours_in_redis():
    redis = FakeStrictRedis(server=FakeServer())
    first, second = (
        RedisStorage(name, redis, ticket_format=AnyFormat())
        for name in ('a', 'a:b'))
    second.store([b'data'], ticket='c')
    assert 'b:c' not in first
    assert list(first) == []
    assert list(second) == ['c']
