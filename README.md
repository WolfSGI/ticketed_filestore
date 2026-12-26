# ticketed_filestore

Store files, and get a ticket for each of them. The ticket is all that is
needed to read or delete the file later.

Each storage has a name, its namespace: an application can have one for the
invoices and another for the pictures, in the same place. No external service is
needed: the files are on the disk. The code that uses a storage only knows its
tickets, not where the files are: they can go [to Amazon S3 or
MinIO](#amazon-s3-and-minio) instead.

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
kept.

## The metadata

`store` returns a `FileInfo`, with the ticket, the namespace, the size, the
checksums, and the metadata of the application:

```python
info = storage.store([b"some ", b"data"], metadata={"filename": "a.txt"})
assert info.namespace == "invoices"
assert list(info.checksums) == ["sha256"]
assert info.metadata == {"filename": "a.txt"}
```

**Only the data is stored.** The storage doesn't list its files, nor give a
`FileInfo` again: keep it yourself, in a database for example.

The checksum is a SHA-256 by default. The other algorithms of `hashlib` are
chosen by name, except `shake_128` and `shake_256`:

```python
storage = BushyStorage("invoices", Path("uploads"), algorithm="blake2b")
assert list(storage.store([b"some data"]).checksums) == ["blake2b"]
```

## The storages

- `ticketed_filestore.fs.BushyStorage` spreads the files over subdirectories,
  named after the start of the ticket.
- `ticketed_filestore.fs.FlatStorage` puts all the files of a namespace in one
  directory.
- `ticketed_filestore.memory.MemoryStorage` keeps the files in memory. It has
  no directory, and is mostly useful in tests.

The first two write in a subdirectory that has the name of the namespace, and
create it if it doesn't exist. They only accept UUIDs as tickets.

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

- The name of an object is the namespace, `/`, and the ticket.
- `open` only asks for what is read, by blocks of 1 MB at least. `stream` is a
  single request: prefer it for a whole file.
- `store` sends the file by parts, without keeping it in memory or on the disk.
- If two files are stored **at the same time** under the same ticket, the last
  one stays, without an error. This can't happen with the tickets of
  `new_ticket`.
- If the process is killed while it stores a file, the parts that were sent stay
  in the bucket, hidden. Add a lifecycle rule to the bucket, that aborts the
  incomplete multipart uploads.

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

## Writing a storage

For other tickets or another layout on the disk, inherit from
`ticketed_filestore.fs.FilesystemStorage`, and define `new_ticket` and
`to_uri`. **`to_uri` must refuse the tickets that lead outside the directory**,
like `../name`, with a `FileNotFoundError`.

To store the files elsewhere, inherit from `ticketed_filestore.meta.Storage`,
and define `write`, `open`, `delete` and `__contains__`. `store` and `stream` are
written with them.
