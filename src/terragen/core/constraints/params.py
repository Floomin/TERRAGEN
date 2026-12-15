"""Hierarchical generation parameters: global -> zone -> object (FR-25).

``Parameters`` is the full, typed parameter set (the *global* level).  Zones and
objects carry *overrides*: plain dicts holding only the keys they change.  Overrides
are validated against ``Parameters`` at construction time (unknown keys and out of
range values are rejected), so merging can never produce an invalid set.

The field list below is a minimal placeholder for stage S1; the real list follows
FR-6 and is finalised in stage S2.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue


class Parameters(BaseModel):
    """Full set of generation parameters with defaults."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    base_level_m: float = 0.0
    amplitude_m: float = Field(default=1000.0, gt=0)
    ruggedness: float = Field(default=0.5, ge=0, le=1)
    roughness: float = Field(default=0.5, ge=0, le=1)
    erosion_strength: float = Field(default=0.3, ge=0, le=1)
    # Hard-peak elevation tolerance (open question in spec; default to be confirmed
    # on the prototype).  Lives in the hierarchy so a zone/peak can tighten or relax it.
    peak_tolerance_m: float = Field(default=1.0, ge=0)


def _validate_overrides(raw: dict[str, JsonValue]) -> dict[str, JsonValue]:
    parsed = Parameters.model_validate(raw)  # raises on unknown key / bad value
    return parsed.model_dump(include=set(raw))  # keep only keys the caller set


ParamOverrides = Annotated[dict[str, JsonValue], AfterValidator(_validate_overrides)]

DEFAULT_PARAMETERS = Parameters()


def apply_overrides(base: Parameters, overrides: dict[str, Any]) -> Parameters:
    """Return ``base`` with ``overrides`` applied (re-validated as a whole)."""
    return Parameters.model_validate({**base.model_dump(), **overrides})
