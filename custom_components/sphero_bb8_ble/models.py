"""Runtime data for a configured BB-8."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .api import BB8Api
from .controller import BB8Controller

if TYPE_CHECKING:
    from .coordinator import BB8Coordinator


@dataclass
class RuntimeData:
    api: BB8Api
    controller: BB8Controller
    coordinator: BB8Coordinator
