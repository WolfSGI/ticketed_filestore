# ticketed_filestore

Store files, and get a ticket for each of them. The ticket is all that is
needed to read or delete the file later.

Each storage has a name, its namespace: an application can have one for the
invoices and another for the pictures, in the same place. No external service is
needed: the files are on the disk. The code that uses a storage only knows its
tickets, not where the files are: they can go [to Amazon S3 or
MinIO](#amazon-s3-and-minio), or [to Redis](#redis) instead.

```
pip install ticketed_filestore
```

## Usage

`store` takes a binary file, or an iterable of bytes:

```python
from io import BytesIO
from pathlib import Path
from ticketed_filestore.fs import BushyStorage


storage = BushyStorage("invoices", Path("uploads"))
info = storage.store(BytesIO(b"some data"))
assert info.size == 9
assert info.ticket in storage

with storage.open(info.ticket) as file:
    file.seek(5)
    assert file.read() == b"data"

assert b"".join(storage.stream(info.ticket)) == b"some data"

storage.delete(info.ticket)
assert info.ticket not in storage
```

- `open` returns a binary file, to read from any position. Close it, or use
  `with`.
- `stream` returns an iterator, which can be the body of a response.
- `open`, `stream` and `delete` raise a `FileNotFoundError` if there is no file
  for the ticket, or if the ticket is malformed: it can come from a URL.

A file that is given to `store` is not closed. If reading it fails, nothing is
kept. A file can be found once it is complete, not while it is written.

## The metadata

`store` returns a `FileInfo`, with the ticket, the namespace, the size, the
checksums, and the metadata of the application:

```python
info = storage.store([b"some ", b"data"], metadata={"filename": "a.txt"})
assert info.namespace == "invoices"
assert list(info.checksums) == ["sha256"]
assert info.metadata == {"filename": "a.txt"}
```

The checksum is a SHA-256 by default. The other algorithms of `hashlib` are
chosen by name, except `shake_128` and `shake_256`:

```python
storage = BushyStorage("invoices", Path("uploads"), algorithm="blake2b")
assert list(storage.store([b"some data"]).checksums) == ["blake2b"]
```

**Only the data is stored**, unless the storage has `infos`: anything that is
used like a dict. `info` then gives the `FileInfo` again. `JSONInfos` writes
them as JSON files, in another storage. It needs
`pip install ticketed_filestore[json]`, that installs
[orjson](https://github.com/ijl/orjson):

```python
from ticketed_filestore.infos import JSONInfos


root = Path("uploads")
storage = BushyStorage("invoices", root / "data", infos=JSONInfos(
    BushyStorage("invoices", root / "infos")))
info = storage.store([b"some data"], metadata={"filename": "a.txt"})
assert storage.info(info.ticket) == info
```

The path is the same on both sides:

```
uploads/data/invoices/7583/92ce/8e80-4b9e-9bd0-3bb9bb400611
uploads/infos/invoices/7583/92ce/8e80-4b9e-9bd0-3bb9bb400611
```

- **Don't use the same directory for both**: the information would have the
  tickets of the files.
- `JSONInfos` accepts the metadata that orjson can write: otherwise, nothing is
  stored. What JSON doesn't have is not converted back: a date is given back as
  a string, in the ISO 8601 format, and a tuple as a list.
- The names of the files are often personal data: they can be read there.

### Listing the files

A storage iterates over the tickets of its namespace, in any order. So do its
`JSONInfos`:

```python
assert info.ticket in list(storage)

names = []
for ticket in storage.infos:
    try:
        names.append(storage.info(ticket).metadata["filename"])
    except FileNotFoundError:
        pass  # Deleted in the meantime.
assert names == ["a.txt"]
```

This reads a JSON file for each ticket, which is fine for some hundreds of them.
To sort or search more files, [keep the information in a
database](https://github.com/WolfSGI/ticketed_filestore/blob/main/docs/database.md).

The files without information, or the opposite, are found by comparing both:

```python
assert set(storage) == set(storage.infos)
```

## The storages

- `ticketed_filestore.fs.BushyStorage` spreads the files over subdirectories,
  named after the start of the ticket.
- `ticketed_filestore.fs.FlatStorage` puts all the files of a namespace in one
  directory.
- `ticketed_filestore.memory.MemoryStorage` keeps the files in memory. It has
  no directory, and is mostly useful in tests.

The namespace is a single name: `/`, `\` and `..` raise a `ValueError`. The first
two write in a subdirectory that has this name, and create it if it doesn't
exist.

### Amazon S3 and MinIO

`S3Storage` needs `pip install ticketed_filestore[s3]`, that installs
[obstore](https://developmentseed.org/obstore/). It receives the bucket, which
must exist:

```
from obstore.store import S3Store
from ticketed_filestore.s3 import S3Storage

# Without credentials, obstore reads the variables AWS_ACCESS_KEY_ID...
bucket = S3Store("my-bucket", region="eu-west-3")
storage = S3Storage("invoices", bucket)
```

For MinIO, add its address: `endpoint="https://minio.example.com"`.

- For the `data` and `infos` of [the metadata](#the-metadata), use two
  `S3Store` of the same bucket: one with `prefix="data"`, the other with
  `prefix="infos"`.
- The name of an object is the namespace, `/`, and the ticket, that can contain
  other `/` with [another format](#the-format-of-the-tickets).
- `open` only asks for what is read, by blocks of 1 MB at least. `stream` is a
  single request: prefer it for a whole file.
- `store` sends the file by parts, without keeping it in memory or on the disk.
- If two files are stored **at the same time** under the same ticket, the last
  one stays, without an error. This can't happen with the tickets of
  `new_ticket`.
- If the process is killed while it stores a file, the parts that were sent stay
  in the bucket, hidden. Add a lifecycle rule to the bucket, that aborts the
  incomplete multipart uploads.

### Redis

`RedisStorage` needs `pip install ticketed_filestore[redis]`. Its files expire
after `ttl` seconds: it suits those that are only needed for a while, such as the
uploads of a form that is not submitted yet.

```
from redis import Redis
from ticketed_filestore.redis import RedisStorage

redis = Redis()
storage = RedisStorage("uploads", redis, ttl=1800, infos=JSONInfos(
    RedisStorage("uploads", redis, ttl=1800, prefix="infos")))
```

- Without `ttl`, the files stay.
- A file is in the memory of Redis, and is read or written as a whole: keep it for
  small files.
- The name of a key is the prefix, which is `data` by default, the namespace and
  the ticket, separated by `:`.
- Redis has to give bytes: don't use `decode_responses=True`.
- To iterate over the tickets, Redis goes through all its keys.

## Several storages

Keep them in a dict, by namespace. A `FileInfo` has the namespace and the ticket:
this is enough to find its file.

```python
storages = {
    name: BushyStorage(name, Path("uploads"))
    for name in ("invoices", "pictures")
}
info = storages["pictures"].store([b"some data"])

with storages[info.namespace].open(info.ticket) as file:
    assert file.read() == b"some data"
```

The storages of the dict can be of different classes.

## Choosing the ticket

A ticket is a random UUID, unless you give one, for example to store a file
that already has its ticket elsewhere. A ticket that is already used raises a
`FileExistsError`, and the first file is left untouched:

```python
ticket = storage.new_ticket()
storage.store([b"first"], ticket=ticket)

try:
    storage.store([b"second"], ticket=ticket)
except FileExistsError:
    pass

assert b"".join(storage.stream(ticket)) == b"first"
```

## The format of the tickets

`ticket_format` makes the tickets of a storage and recognizes them. It is a
`UUIDFormat`, unless you give an object with these two methods:

```python
import secrets
from ticketed_filestore.fs import FlatStorage


class ShortFormat:

    def generate(self):
        return secrets.token_hex(8)

    def verify(self, ticket):
        return len(ticket) == 16 and ticket.isalnum()


storage = FlatStorage("short", Path("uploads"), ticket_format=ShortFormat())
ticket = storage.store([b"some data"]).ticket
assert len(ticket) == 16
assert list(storage) == [ticket]
```

A ticket that `verify` refuses is unknown: nothing is read or stored under it. The
storages of `infos` need the same format.

Whatever the format is, a ticket never leads outside its namespace:

- `FlatStorage` and `BushyStorage` refuse `/`, `\`, `:`, and an end in `.part`.
  `BushyStorage` also needs a `-` in the ninth place, as in a UUID.
- `S3Storage` accepts `/`, but neither `..` nor an empty part.
- `RedisStorage` refuses `:`.
- `MemoryStorage` has no path: it accepts any ticket, without `verify`.

**Don't use the name of a file sent by a visitor as its ticket**: two visitors
can send the same name. Keep it in the `metadata`.

## Writing a storage

For another layout on the disk, inherit from
`ticketed_filestore.fs.FilesystemStorage`, and define `to_uri` and `__iter__`,
that finds the tickets from the paths. **`to_uri` must call `check_ticket`**: it
raises a `FileNotFoundError` for a ticket such as `../name`.

To store the files elsewhere, inherit from `ticketed_filestore.meta.Storage`,
and define `write`, `open`, `remove`, `__contains__` and `__iter__`. The other
methods are written with them.
