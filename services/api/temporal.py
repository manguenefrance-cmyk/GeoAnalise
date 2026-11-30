"""Validate temporal inputs before reserving quota and again in the worker."""

from datetime import datetime
from typing import Sequence

from services.processor.sensors import SENTINEL

from .db import Analysis


def validate_temporal_inputs(
    inputs: Sequence[Analysis | None], *, aoi_id: str, project_id: str
) -> None:
    if len(inputs) != 2 or any(a is None or a.status != "succeeded" for a in inputs):
        raise ValueError("TWO_SUCCESSFUL_INPUTS_REQUIRED")
    earlier, later = inputs
    if earlier.provenance.get("sensor", SENTINEL) != later.provenance.get("sensor", SENTINEL):
        raise ValueError("CROSS_SENSOR_TEMPORAL_COMPARISON_REQUIRES_HARMONIZATION")
    if (
        earlier.operation_kind != "index"
        or later.operation_kind != "index"
        or earlier.operation_id != later.operation_id
    ):
        raise ValueError("TEMPORAL_SEMANTICS_MISMATCH")
    if any(a.aoi_id != aoi_id or a.project_id != project_id for a in inputs):
        raise ValueError("TEMPORAL_AOI_MISMATCH")
    try:
        dates = [datetime.fromisoformat(a.provenance.get("acquired_at", "")) for a in inputs]
        if any(d.utcoffset() is None for d in dates) or dates[1] <= dates[0] or earlier.id == later.id:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ValueError("TEMPORAL_ORDER_REQUIRED") from exc
