"""Latest file-transfer state, independent of command results and terminal layout."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class TransferProgress:
    direction: Literal["uplink", "downlink"]
    transferred: int = 0
    total: int | None = None
    phase: str = "waiting"


TransferCallback = Callable[[TransferProgress], None]


def report(
    callback: TransferCallback | None,
    direction: Literal["uplink", "downlink"],
    transferred: int = 0,
    total: int | None = None,
    phase: str = "waiting",
) -> None:
    if callback is not None:
        callback(TransferProgress(direction, transferred, total, phase))
