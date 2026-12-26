# Keeping the information in a database

A storage only keeps the data. What `store` returns, and the name of the files
first of all, can go to an SQL database, in two ways:

- [Given to the storage](#given-to-the-storage) as its `infos`: it writes and
  deletes the information with the file.
- [In a table of the application](#in-a-table-of-the-application): the storage
  doesn't know it, and only opens the files.

The examples use [SQLModel](https://sqlmodel.tiangolo.com), that is not a
dependency of ticketed_filestore.

## Given to the storage

`infos` is used like a dict, whose keys are the tickets, and whose values are
the fields of a `FileInfo`. This class keeps them in a table:

```python
from datetime import datetime, timezone
from pathlib import Path
from sqlmodel import (
    JSON, Column, Field, Session, SQLModel, create_engine, select)
from ticketed_filestore.fs import BushyStorage


class StoredFile(SQLModel, table=True):
    # The storages share the table: each one has its namespace.
    namespace: str = Field(primary_key=True)
    ticket: str = Field(primary_key=True)
    size: int
    checksums: dict = Field(sa_column=Column(JSON))
    # "metadata" is a reserved name in SQLAlchemy.
    details: dict = Field(sa_column=Column(JSON))
    created: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), index=True)


class SQLInfos:

    def __init__(self, engine, namespace):
        self.engine = engine
        self.namespace = namespace

    def __setitem__(self, ticket, info):
        with Session(self.engine) as session:
            session.merge(StoredFile(
                namespace=self.namespace,
                ticket=ticket,
                size=info["size"],
                checksums=info["checksums"],
                details=info["metadata"],
            ))
            session.commit()

    def __getitem__(self, ticket):
        with Session(self.engine) as session:
            row = session.get(StoredFile, (self.namespace, ticket))
            if row is None:
                raise KeyError(ticket)
            return {
                "ticket": row.ticket,
                "namespace": row.namespace,
                "size": row.size,
                "checksums": row.checksums,
                "metadata": row.details,
            }

    def __delitem__(self, ticket):
        with Session(self.engine) as session:
            row = session.get(StoredFile, (self.namespace, ticket))
            if row is None:
                raise KeyError(ticket)
            session.delete(row)
            session.commit()

    def __contains__(self, ticket):
        with Session(self.engine) as session:
            return session.get(
                StoredFile, (self.namespace, ticket)) is not None

    def __iter__(self):
        with Session(self.engine) as session:
            tickets = session.exec(
                select(StoredFile.ticket)
                .where(StoredFile.namespace == self.namespace)).all()
        return iter(tickets)
```

The storage is used as with any `infos`:

```python
engine = create_engine("sqlite:///files.db")
SQLModel.metadata.create_all(engine)

storage = BushyStorage(
    "pictures", Path("uploads"), infos=SQLInfos(engine, "pictures"))

for name in ("cat.jpg", "dog.jpg", "owl.jpg"):
    info = storage.store([b"some data"], metadata={"filename": name})

assert storage.info(info.ticket) == info
assert set(storage.infos) == set(storage)

storage.delete(info.ticket)
assert info.ticket not in storage.infos
```

Each method opens an SQL session of its own and commits it at once. A storage
lives as long as the application, and is shared by its threads: it can't use the
SQL session of a request. So **the file stays if the request fails later**, with
its information. To avoid it, call `store` last.

The metadata go to a JSON column: a date is refused by default, and nothing is
stored then.

### Listing the files

`storage.info` makes a query for each file. A page that shows a list asks the
database directly: one query sorts the files and only reads those of the page,
even if the files are on S3.

```python
def list_files(namespace, page, size=20):
    with Session(engine) as session:
        return session.exec(
            select(StoredFile)
            .where(StoredFile.namespace == namespace)
            .order_by(StoredFile.created.desc(), StoredFile.ticket)
            .offset(page * size)
            .limit(size)).all()


files = list_files("pictures", page=0)
assert [file.details["filename"] for file in files] == ["dog.jpg", "cat.jpg"]
```

To sort or search by name, give it a column of its own, as `created`.

## In a table of the application

Often, the file belongs to something that the application already has in its
database. The ticket is then a column like the others, and the storage has no
`infos`:

```python
class Invoice(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    customer: str = Field(index=True)
    filename: str
    ticket: str = Field(unique=True)


SQLModel.metadata.create_all(engine)
invoices = BushyStorage("invoices", Path("uploads"))


def add_invoice(session, customer, filename, data):
    info = invoices.store(data)
    invoice = Invoice(
        customer=customer, filename=filename, ticket=info.ticket)
    session.add(invoice)
    return invoice


with Session(engine) as session:
    add_invoice(session, "Zoe", "march.pdf", [b"42 EUR"])
    add_invoice(session, "Adam", "april.pdf", [b"12 EUR"])
    session.commit()

with Session(engine) as session:
    for invoice in session.exec(select(Invoice).order_by(Invoice.customer)):
        with invoices.open(invoice.ticket) as file:
            print(invoice.customer, invoice.filename, file.read())
```

The storage doesn't take part in the SQL transaction. What can remain after a
failure is a file that nothing refers to, never a row without its file, if:

- the file is stored **before** the SQL session is committed,
- the file is deleted **after** it:

```python
with Session(engine) as session:
    invoice = session.exec(
        select(Invoice).where(Invoice.customer == "Zoe")).one()
    ticket = invoice.ticket
    session.delete(invoice)
    session.commit()
invoices.delete(ticket)
```

### Finding the orphans

The tickets come from the files themselves: iterating over the storage also
gives those that the database doesn't know.

```python
with Session(engine) as session:
    add_invoice(session, "Eve", "may.pdf", [b"7 EUR"])
    session.rollback()  # An error, for example.


def find_orphans(session):
    tickets = set(invoices)
    return tickets - set(session.exec(select(Invoice.ticket)))


with Session(engine) as session:
    orphans = find_orphans(session)
assert len(orphans) == 1

for ticket in orphans:
    invoices.delete(ticket)
```

**Don't delete them while the application stores files**: that of a request
whose SQL session is not committed yet looks like an orphan.
