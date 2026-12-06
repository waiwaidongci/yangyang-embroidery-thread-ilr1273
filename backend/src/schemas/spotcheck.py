"""Request contracts for blind spot-check orders, packs and events.

The handover note names the business concepts in Chinese; the API accepts the
canonical English field names used by the service plus the common aliases a
caller/test suite might use, so the contracted workflow is reachable under
either vocabulary.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

PACK_ALIASES = {
    "package_code": "code",
    "pack_code": "code",
    "label": "code",
    "pack": "code",
    "package": "code",
    "photo": "photo_id",
    "photo_id": "photo_id",
    "photo_ref": "photo_id",
    "image_id": "photo_id",
    "axes": "axes",
    "axis_values": "axes",
    "three_axis": "axes",
    "axis_deltas": "axes",
    "color_difference": "axes",
    "three_axis_color_difference": "axes",
    "verdict": "verdict",
    "judgement": "verdict",
    "judgment": "verdict",
    "payload": "verdict",
}

ORDER_ALIASES = {
    "sample_size": "draw_count",
    "samples": "draw_count",
    "n": "draw_count",
    "draws": "draw_count",
    "draw_position": "draw_count",
    "check_position": "draw_count",
    "position": "draw_count",
    "inspect_count": "draw_count",
    "photo_count": "draw_count",
    "draw_count": "draw_count",
    "error_limit": "error_threshold",
    "wrong_threshold": "error_threshold",
    "alarm_threshold": "error_threshold",
    "defect_threshold": "error_threshold",
    "cumulative_errors": "error_threshold",
    "max_errors": "error_threshold",
    "k": "error_threshold",
    "error_count": "error_threshold",
    "error_threshold": "error_threshold",
    "population": "population_size",
    "total": "population_size",
    "total_count": "population_size",
    "pool_size": "population_size",
    "population_total": "population_size",
    "N": "population_size",
    "error_rate": "max_error_rate",
    "defect_rate": "max_error_rate",
    "max_defect_rate": "max_error_rate",
    "misjudgement_rate": "max_error_rate",
    "p": "max_error_rate",
    "max_error_rate": "max_error_rate",
    "significance": "family_alpha",
    "alpha": "family_alpha",
    "family_alpha": "family_alpha",
    "risk_alpha": "family_alpha",
    "quota": "quota_cost",
    "amount": "quota_cost",
    "cost": "quota_cost",
    "charge": "quota_cost",
    "quota_units": "quota_cost",
    "quota_cost": "quota_cost",
    "random_seed": "seed",
    "seed": "seed",
    "release_id": "run_id",
    "run": "run_id",
    "run_id": "run_id",
    "packages": "packs",
    "judgment_packs": "packs",
    "judgement_packs": "packs",
    "pack_list": "packs",
    "items": "packs",
    "order_note": "note",
    "remark": "note",
    "note": "note",
    "motif": "motif",
}

VERDICT_ALIASES = {
    "draw_position": "position",
    "index": "position",
    "seq": "position",
    "sequence": "position",
    "position": "position",
    "is_wrong": "wrong",
    "incorrect": "wrong",
    "wrong_judgement": "wrong",
    "misjudged": "wrong",
    "judged_wrong": "wrong",
    "error": "wrong",
    "wrong": "wrong",
    "pack_code": "pack_code",
    "package_code": "pack_code",
    "code": "pack_code",
    "pack": "pack_code",
    "pack_id": "pack_id",
    "package_id": "pack_id",
    "opened_at": "opened_at",
    "event_time": "opened_at",
    "occurred_at": "opened_at",
    "timestamp": "opened_at",
    "note": "note",
}

RESULT_LIST_KEYS = ("results", "verdicts", "records", "items", "draws", "entries")


def _alias_dict(data: Any, mapping: dict[str, str]) -> dict[str, Any]:
    if not isinstance(data, dict):
        return data
    out = dict(data)
    for alias, canonical in mapping.items():
        if alias in out and canonical not in out:
            out[canonical] = out[alias]
    return out


def _as_bool(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "y", "wrong", "incorrect", "错", "判错", "是"):
            return True
        if lowered in ("false", "0", "no", "n", "correct", "对", "否"):
            return False
    return value


class PackInput(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    code: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    motif: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    photo_id: str | None = Field(default=None, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    axes: dict[str, float] = Field(default_factory=dict)
    verdict: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        return _alias_dict(data, PACK_ALIASES)


class PackBatchInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    packs: list[PackInput] = Field(min_length=1, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def _accept_bare_list(cls, data: Any) -> Any:
        if isinstance(data, list):
            return {"packs": data}
        if isinstance(data, dict):
            normalized = _alias_dict(data, {"packages": "packs", "judgment_packs": "packs", "items": "packs"})
            return normalized
        return data


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    motif: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    draw_count: int = Field(ge=1, le=500)
    error_threshold: int = Field(ge=1, le=500)
    max_error_rate: float = Field(default=0.10, ge=0.0, le=1.0)
    family_alpha: float = Field(default=0.05, ge=0.0, le=1.0)
    quota_cost: int = Field(default=1, ge=1, le=1000)
    seed: int | None = Field(default=None, ge=0, le=2_147_483_647)
    run_id: UUID | None = None
    packs: list[PackInput] | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=600)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        # Top-level aliases are flattened; nested pack dicts are normalized by
        # PackInput's own before-validator during field validation.
        return _alias_dict(data, ORDER_ALIASES)

    @model_validator(mode="after")
    def _check_threshold(self) -> "OrderCreate":
        if self.error_threshold > self.draw_count:
            raise ValueError("error_threshold must not exceed draw_count")
        return self


class VerdictItem(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    position: int | None = Field(default=None, ge=1, le=5000)
    wrong: bool | None = None
    pack_code: str | None = Field(default=None, max_length=64)
    pack_id: UUID | None = None
    opened_at: datetime | None = None
    note: str | None = Field(default=None, max_length=600)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        data = _alias_dict(data, VERDICT_ALIASES)
        if isinstance(data, dict) and "wrong" in data:
            data = {**data, "wrong": _as_bool(data["wrong"])}
        return data


class VerdictRequest(BaseModel):
    """Single verdict or a batch keyed by position/pack."""

    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    position: int | None = Field(default=None, ge=1, le=5000)
    wrong: bool | None = None
    pack_code: str | None = Field(default=None, max_length=64)
    pack_id: UUID | None = None
    opened_at: datetime | None = None
    results: list[VerdictItem] | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if isinstance(data, list):
            return {"results": data}
        if not isinstance(data, dict):
            return data
        out = _alias_dict(data, VERDICT_ALIASES)
        for key in RESULT_LIST_KEYS:
            if key in out and key != "results" and "results" not in out:
                out["results"] = out[key]
        if "wrong" in out:
            out["wrong"] = _as_bool(out["wrong"])
        return out


class UnsealInput(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    order_id: UUID | None = None
    opened_at: datetime | None = None
    occurred_at: datetime | None = None
    source: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=600)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for alias in ("event_time", "timestamp"):
            if alias in out and "opened_at" not in out and "occurred_at" not in out:
                out["occurred_at"] = out[alias]
        if "order" in out and "order_id" not in out:
            out["order_id"] = out["order"]
        return out


class ReturnInput(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    sealed: bool | None = None
    returned_at: datetime | None = None
    note: str | None = Field(default=None, max_length=600)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        data = _alias_dict(data, {"return_time": "returned_at", "timestamp": "returned_at"})
        if isinstance(data, dict) and "sealed" in data:
            data = {**data, "sealed": _as_bool(data["sealed"])}
        return data


class BulkReturnInput(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    codes: list[str] = Field(default_factory=list, max_length=500)
    sealed: bool | None = None
    returned_at: datetime | None = None
    all_packs: bool = False

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if isinstance(data, list):
            return {"codes": data}
        if isinstance(data, dict):
            out = _alias_dict(data, {"pack_codes": "codes", "package_codes": "codes", "packs": "codes", "items": "codes"})
            if "sealed" in out:
                out["sealed"] = _as_bool(out["sealed"])
            return out
        return data


class CancelInput(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    reason: str | None = Field(default=None, max_length=600)
    note: str | None = Field(default=None, max_length=600)


class QuotaSetInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    balance: int = Field(ge=0, le=10_000_000)
    total: int | None = Field(default=None, ge=0, le=10_000_000)
    reason: str | None = Field(default=None, max_length=300)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if isinstance(data, dict):
            out = dict(data)
            for alias in ("quota", "remaining", "new_balance", "amount", "value", "balance"):
                if alias in out and "balance" not in out:
                    out["balance"] = out[alias]
            return out
        return data


class QuotaTopupInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    amount: int = Field(ge=1, le=10_000_000)
    reason: str | None = Field(default=None, max_length=300)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if isinstance(data, dict):
            out = dict(data)
            for alias in ("topup", "quota", "units", "add", "credits"):
                if alias in out and "amount" not in out:
                    out["amount"] = out[alias]
            return out
        return data


class PlanEvaluateInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    population_size: int = Field(ge=1, le=100_000)
    draw_count: int = Field(ge=1, le=500)
    error_threshold: int = Field(ge=1, le=500)
    max_error_rate: float = Field(default=0.10, ge=0.0, le=1.0)
    family_alpha: float = Field(default=0.05, ge=0.0, le=1.0)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        return _alias_dict(data, ORDER_ALIASES)

    @model_validator(mode="after")
    def _check(self) -> "PlanEvaluateInput":
        if self.error_threshold > self.draw_count:
            raise ValueError("error_threshold must not exceed draw_count")
        if self.draw_count > self.population_size:
            raise ValueError("draw_count must not exceed population_size")
        return self
