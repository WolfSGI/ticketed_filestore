import shelve
from datetime import date

import pytest
from obstore.store import MemoryStore
from ticketed_filestore.fs import BushyStorage, FlatStorage
from ticketed_filestore.infos import JSONInfos
from ticketed_filestore.memory import MemoryStorage
from ticketed_filestore.s3 import S3Storage


TICKET = '12345678-1234-4678-9234-567812345678'
METADATA = {'filename': 'déjà vu.txt', 'content_type': 'text/plain'}


@pytest.fixture(params=['dict', 'shelve', 'flat', 'bushy', 'memory', 's3'])
def storage(request, tmp_path):
    if request.param == 'dict':
        yield MemoryStorage('test', infos={})
    elif request.param == 'shelve':
        with shelve.open(tmp_path / 'infos') as infos:
            yield BushyStorage('test', tmp_path, infos=infos)
    else:
        buckets = {'data': MemoryStore(), 'infos': MemoryStore()}
        make = {
            'flat': lambda place, **kw: FlatStorage('test', tmp_path / place, **kw),
            'bushy': lambda place, **kw: BushyStorage(
                'test', tmp_path / place, **kw),
            'memory': lambda place, **kw: MemoryStorage('test', **kw),
            's3': lambda place, **kw: S3Storage(
                'test', buckets[place], **kw),
        }[request.param]
        yield make('data', infos=JSONInfos(make('infos')))


def test_infos(storage):
    info = storage.store([b'data'], metadata=METADATA)
    assert storage.info(info.ticket) == info
    storage.delete(info.ticket)
    assert info.ticket not in storage
    assert info.ticket not in storage.infos
    for method in storage.info, storage.delete:
        with pytest.raises(FileNotFoundError):
            method(info.ticket)


def test_used_ticket(storage):
    info = storage.store([b'first'], TICKET, METADATA)
    with pytest.raises(FileExistsError):
        storage.store([b'second'], TICKET)
    assert storage.info(TICKET) == info


def test_file_from_before(storage):
    """It was stored without `infos`."""
    storage.write(TICKET, iter([b'data']))
    with pytest.raises(FileNotFoundError):
        storage.info(TICKET)
    storage.delete(TICKET)
    assert TICKET not in storage


def test_metadata_that_is_not_json(tmp_path):
    storage = BushyStorage('test', tmp_path / 'data', infos=JSONInfos(
        BushyStorage('test', tmp_path / 'infos')))
    with pytest.raises(TypeError):
        storage.store([b'data'], TICKET, {'date': date(2026, 12, 26)})
    assert TICKET not in storage
    assert TICKET not in storage.infos
    storage.store([b'data'], TICKET)


def test_failed_deletion(storage, monkeypatch):
    """Whatever fails, a second try finishes the work."""
    def fail(*args):
        raise OSError

    storage.store([b'data'], TICKET, METADATA)
    with monkeypatch.context() as patch:
        patch.setattr(storage, 'remove', fail)
        with pytest.raises(OSError):
            storage.delete(TICKET)
    assert TICKET in storage
    storage.delete(TICKET)
    assert TICKET not in storage


@pytest.mark.parametrize('cls', [FlatStorage, BushyStorage])
def test_two_trees(cls, tmp_path):
    """The same path on both sides, whatever the namespaces are."""
    names = ('data', 'infos', 'test', 'test.infos', '1234')
    storages = [
        cls(name, tmp_path / 'data', infos=JSONInfos(
            cls(name, tmp_path / 'infos')))
        for name in names]
    for storage in storages:
        storage.store([storage.namespace.encode()], TICKET)

    data, infos = (
        {path.relative_to(tmp_path / place)
         for path in (tmp_path / place).rglob('*') if path.is_file()}
        for place in ('data', 'infos'))
    assert data == infos
    assert len(data) == len(names)
    for storage in storages:
        assert b''.join(storage.stream(TICKET)) == storage.namespace.encode()
        assert storage.info(TICKET).namespace == storage.namespace

    storages[0].delete(TICKET)
    assert all(TICKET in storage for storage in storages[1:])
    assert all(TICKET in storage.infos for storage in storages[1:])
