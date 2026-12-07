from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager

import sqlalchemy
from sqlalchemy import Engine, Integer, String, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import QueuePool


class Base(DeclarativeBase):
    """Base declarative class for inventory_service models."""


class InventoryItem(Base):
    """Inventory item stored in PostgreSQL / SQLite."""

    __tablename__ = "inventory_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    stock: Mapped[int] = mapped_column(Integer, nullable=False, default=100000)
    unit_price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=2500)


def create_inventory_engine(database_url: str | None = None) -> Engine:
    """Create SQLAlchemy engine for inventory_service."""
    url = database_url or os.environ.get("DATABASE_URL") or "sqlite:///./inventory.db"
    if url.startswith("sqlite"):
        return sqlalchemy.create_engine(url, connect_args={"check_same_thread": False})
    return sqlalchemy.create_engine(
        url,
        poolclass=QueuePool,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
    )


def init_inventory_db(engine: Engine) -> sessionmaker[Session]:
    """Create tables and idempotently seed demo inventory SKUs."""
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with session_factory() as session:
        existing = session.execute(select(InventoryItem.sku)).scalars().all()
        existing_set = set(existing)
        to_add = [
            InventoryItem(
                sku=f"SKU-{100 + i}",
                name=f"Sentinel Demo Item {100 + i}",
                stock=100000,
                unit_price_cents=1999 + i * 100,
            )
            for i in range(40)
            if f"SKU-{100 + i}" not in existing_set
        ]
        if to_add:
            session.add_all(to_add)
            session.commit()
    return session_factory


@contextmanager
def session_scope(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a transactional database session and always close it."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
