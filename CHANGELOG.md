# Changelog

## 0.1 (2026-12-26)

First release:

- `FlatStorage` and `BushyStorage` store files in a directory, `MemoryStorage`
  in memory, and `S3Storage` in a bucket of Amazon S3 or MinIO, with the extra
  `s3`. Each has a namespace, that keeps its files apart.
- `store` returns a `FileInfo`: the ticket, the namespace, the size, the checksum
  of what was written, and the metadata of the application.
- `infos` keeps this `FileInfo`, in anything that is used like a dict, or in JSON
  files with `JSONInfos` and the extra `json`. `info` gives it again. Without
  `infos`, keeping it is up to the application.
- `open` returns a file, `stream` an iterator.
- A storage iterates over its tickets.
- `delete` and `in` work from the ticket too. On the disk and in a bucket, only
  the UUIDs are accepted.
