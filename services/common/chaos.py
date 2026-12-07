from __future__ import annotations

import contextlib
import gc
import threading
from typing import Any


class ChaosState:
    """Thread-safe fault injection state controller for demo services."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.db_pool_exhaustion: bool = False
        self.held_connections: list[Any] = []
        self.downstream_latency_seconds: float = 0.0
        self.bad_config_env: bool = False
        self.tax_rate_raw: str = "0.08"
        self.memory_leak_pressure: bool = False
        self.leaked_buffers: list[bytearray] = []
        self.n_plus_one_query: bool = False
        self.traffic_burst_active: bool = False

    def activate_fault(self, fault_id: str) -> dict[str, Any]:
        """Enable a deterministic fault by ID."""
        with self._lock:
            if fault_id == "db_pool_exhaustion":
                self.db_pool_exhaustion = True
            elif fault_id == "downstream_latency_spike":
                self.downstream_latency_seconds = 3.5
            elif fault_id == "bad_config_env":
                self.bad_config_env = True
                self.tax_rate_raw = "INVALID_FLOAT"
            elif fault_id == "memory_leak_pressure":
                self.memory_leak_pressure = True
            elif fault_id == "n_plus_one_query":
                self.n_plus_one_query = True
            elif fault_id == "false_positive_traffic_burst":
                self.traffic_burst_active = True
            else:
                raise ValueError(f"Unknown fault_id: {fault_id}")
            return self.snapshot()

    def clear_fault(self, fault_id: str) -> dict[str, Any]:
        """Disable a single fault by ID and release any associated resources."""
        with self._lock:
            if fault_id == "db_pool_exhaustion":
                self.db_pool_exhaustion = False
                self._release_connections()
            elif fault_id == "downstream_latency_spike":
                self.downstream_latency_seconds = 0.0
            elif fault_id == "bad_config_env":
                self.bad_config_env = False
                self.tax_rate_raw = "0.08"
            elif fault_id == "memory_leak_pressure":
                self.memory_leak_pressure = False
                self.leaked_buffers.clear()
                gc.collect()
            elif fault_id == "n_plus_one_query":
                self.n_plus_one_query = False
            elif fault_id == "false_positive_traffic_burst":
                self.traffic_burst_active = False
            else:
                raise ValueError(f"Unknown fault_id: {fault_id}")
            return self.snapshot()

    def reset(self) -> dict[str, Any]:
        """Reset all fault toggles and release held connections/memory."""
        with self._lock:
            self.db_pool_exhaustion = False
            self._release_connections()
            self.downstream_latency_seconds = 0.0
            self.bad_config_env = False
            self.tax_rate_raw = "0.08"
            self.memory_leak_pressure = False
            self.leaked_buffers.clear()
            self.n_plus_one_query = False
            self.traffic_burst_active = False
            gc.collect()
            return self.snapshot()

    def leak_chunk(self, mb: int = 5) -> int:
        """Append an in-memory chunk when memory_leak_pressure is enabled."""
        with self._lock:
            if self.memory_leak_pressure:
                buf = bytearray(mb * 1024 * 1024)
                # Touch pages so OS RSS rises deterministically
                for idx in range(0, len(buf), 4096):
                    buf[idx] = 1
                self.leaked_buffers.append(buf)
            return sum(len(b) for b in self.leaked_buffers)

    def retained_bytes(self) -> int:
        """Return total retained bytes in leaked buffers."""
        with self._lock:
            return sum(len(b) for b in self.leaked_buffers)

    def _release_connections(self) -> None:
        for conn in self.held_connections:
            with contextlib.suppress(Exception):
                conn.close()
        self.held_connections.clear()

    def snapshot(self) -> dict[str, Any]:
        """Return serializable snapshot of all active fault states."""
        with self._lock:
            return {
                "db_pool_exhaustion": self.db_pool_exhaustion,
                "held_connections": len(self.held_connections),
                "downstream_latency_seconds": self.downstream_latency_seconds,
                "bad_config_env": self.bad_config_env,
                "tax_rate_raw": self.tax_rate_raw,
                "memory_leak_pressure": self.memory_leak_pressure,
                "leaked_bytes": sum(len(b) for b in self.leaked_buffers),
                "n_plus_one_query": self.n_plus_one_query,
                "traffic_burst_active": self.traffic_burst_active,
            }
