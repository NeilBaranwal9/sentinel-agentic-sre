from __future__ import annotations

import os
import threading
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime

import sqlalchemy
from sqlalchemy import DateTime, Engine, Integer, String, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import QueuePool

from services.common.metrics import DB_POOL_CAPACITY, DB_POOL_CHECKED_OUT

POOL_SIZE = 3
MAX_OVERFLOW = 2
TOTAL_POOL_CAPACITY = POOL_SIZE + MAX_OVERFLOW


class Base(DeclarativeBase):
    """Base declarative class for order_service models."""


class CatalogItem(Base):
    """Catalog reference rows used for healthy bulk vs N+1 lookup paths."""

    __tablename__ = "catalog_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    unit_price_cents: Mapped[int] = mapped_column(Integer, nullable=False)


class Order(Base):
    """Order record stored in PostgreSQL / SQLite."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    total_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CONFIRMED")
    note: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


def create_order_engine(database_url: str | None = None, pool_timeout: float = 0.8) -> Engine:
    """Create SQLAlchemy engine with bounded small pool so pool exhaustion is deterministic."""
    url = database_url or os.environ.get("DATABASE_URL") or "sqlite:///./orders.db"
    if url.startswith("sqlite"):
        engine = sqlalchemy.create_engine(
            url,
            connect_args={"check_same_thread": False},
            poolclass=QueuePool,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
            pool_timeout=pool_timeout,
        )
    else:
        engine = sqlalchemy.create_engine(
            url,
            poolclass=QueuePool,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
            pool_timeout=pool_timeout,
            pool_pre_ping=True,
        )

    DB_POOL_CAPACITY.labels(service="order-service").set(TOTAL_POOL_CAPACITY)
    DB_POOL_CHECKED_OUT.labels(service="order-service").set(0)
    counter_lock = threading.Lock()
    checked_out = {"count": 0}

    @event.listens_for(engine, "checkout")
    def _on_checkout(_dbapi_conn: object, _conn_record: object, _conn_proxy: object) -> None:
        with counter_lock:
            checked_out["count"] += 1
            DB_POOL_CHECKED_OUT.labels(service="order-service").set(checked_out["count"])

    @event.listens_for(engine, "checkin")
    def _on_checkin(_dbapi_conn: object, _conn_record: object) -> None:
        with counter_lock:
            checked_out["count"] = max(0, checked_out["count"] - 1)
            DB_POOL_CHECKED_OUT.labels(service="order-service").set(checked_out["count"])

    return engine


def init_order_db(engine: Engine) -> sessionmaker[Session]:
    """Create order_service tables and idempotently seed catalog rows."""
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with session_factory() as session:
        existing = set(session.execute(select(CatalogItem.sku)).scalars().all())
        items = [
            CatalogItem(
                sku=f"SKU-{100 + i}",
                unit_price_cents=1999 + i * 100,
            )
            for i in range(40)
            if f"SKU-{100 + i}" not in existing
        ]
        if items:
            session.add_all(items)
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
