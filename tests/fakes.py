"""Shared test helpers: load integration modules without Home Assistant installed.

Modules are imported through a synthetic package whose ``__path__`` points at the
component directory, so the real package ``__init__`` (which needs Home Assistant)
is never executed. Pure-core modules need nothing else; HA-facing tests install
their own stub modules before calling :func:`load`.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.machinery
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "sphero_bb8_ble"
PACKAGE = "_bb8_under_test"


def module(name: str, **attributes: Any) -> ModuleType:
    """Build a stub module with the given attributes."""
    result = ModuleType(name)
    result.__dict__.update(attributes)
    return result


def _ensure_package() -> None:
    if PACKAGE not in sys.modules:
        spec = importlib.machinery.ModuleSpec(PACKAGE, None, is_package=True)
        spec.submodule_search_locations = [str(COMPONENT)]
        package = importlib.util.module_from_spec(spec)
        package.__path__ = [str(COMPONENT)]
        sys.modules[PACKAGE] = package


def load(name: str) -> ModuleType:
    """Import ``custom_components.sphero_bb8_ble.<name>`` under the test package."""
    _ensure_package()
    return importlib.import_module(f"{PACKAGE}.{name}")


def unload_all() -> None:
    """Forget every module loaded under the test package (for HA stub isolation)."""
    for key in [k for k in sys.modules if k == PACKAGE or k.startswith(PACKAGE + ".")]:
        del sys.modules[key]


class FakeClock:
    """Monotonic clock whose ``sleep`` advances time instantly."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += max(0.0, seconds)
        await asyncio.sleep(0)  # yield, so cancellation can interleave as in real life


class FakeTransport:
    """Records commands sent through the motion/light transport interface."""

    def __init__(self, power: object = None, power_fresh: bool = True) -> None:
        self.sent: list[object] = []
        self.power = power
        self.power_fresh = power_fresh
        self.fail_with: BaseException | None = None
        self.urgent: list[object] = []

    async def send(
        self,
        command: object,
        *,
        want_reply: bool = False,
        connect: bool = True,
        urgent: bool = False,
    ) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(command)
        if urgent:
            self.urgent.append(command)
        await asyncio.sleep(0)

    def cids(self) -> list[int]:
        return [command.cid for command in self.sent]  # type: ignore[attr-defined]
