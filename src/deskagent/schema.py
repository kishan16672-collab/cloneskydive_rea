"""Strict JSON action schema shared by every LLM provider.

The canonical coordinate grid is 0-1000 relative to the supplied screenshot.
As a convenience, if both ``x`` and ``y`` (or both ``from`` and ``to`` points)
are in 0.0..1.0, they are treated as a unit interval and scaled to 0-1000.
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .geometry import DEFAULT_COORDINATE_SPACE

Space = DEFAULT_COORDINATE_SPACE
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class ScreenPoint(StrictModel):
    x: float = Field(ge=0, le=Space)
    y: float = Field(ge=0, le=Space)

    @model_validator(mode="before")
    @classmethod
    def _unit_interval_alias(cls, data: Any) -> Any:
        if isinstance(data, dict):
            x, y = data.get("x"), data.get("y")
            if (
                isinstance(x, (int, float))
                and isinstance(y, (int, float))
                and not isinstance(x, bool)
                and not isinstance(y, bool)
                and 0 <= x <= 1
                and 0 <= y <= 1
            ):
                return {**data, "x": x * Space, "y": y * Space}
        return data


class ScreenBox(StrictModel):
    x: float = Field(ge=0, le=Space)
    y: float = Field(ge=0, le=Space)
    width: float = Field(gt=0, le=Space)
    height: float = Field(gt=0, le=Space)

    @model_validator(mode="after")
    def _within_grid(self) -> ScreenBox:
        if self.x + self.width > Space + 1e-6 or self.y + self.height > Space + 1e-6:
            raise ValueError("box exceeds the coordinate grid")
        return self


class ClickAction(StrictModel):
    type: Literal["click"]
    x: float = Field(ge=0, le=Space)
    y: float = Field(ge=0, le=Space)
    button: Literal["left", "right", "middle"] = "left"
    hold_ms: int = Field(default=0, ge=0, le=5000)
    reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _unit_interval_alias(cls, data: Any) -> Any:
        return _scale_point_fields(data)


class DoubleClickAction(StrictModel):
    type: Literal["double_click"]
    x: float = Field(ge=0, le=Space)
    y: float = Field(ge=0, le=Space)
    button: Literal["left", "right", "middle"] = "left"
    reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _unit_interval_alias(cls, data: Any) -> Any:
        return _scale_point_fields(data)


class RightClickAction(StrictModel):
    type: Literal["right_click"]
    x: float = Field(ge=0, le=Space)
    y: float = Field(ge=0, le=Space)
    reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _unit_interval_alias(cls, data: Any) -> Any:
        return _scale_point_fields(data)


class TypeAction(StrictModel):
    type: Literal["type"]
    text: str = Field(min_length=1, max_length=10000)
    interval_ms: int = Field(default=0, ge=0, le=1000)
    clear_first: bool = False
    reason: str | None = None


class HotkeyAction(StrictModel):
    type: Literal["hotkey"]
    keys: list[str] = Field(min_length=1, max_length=5)
    hold_ms: int = Field(default=0, ge=0, le=5000)
    reason: str | None = None


class ScrollAction(StrictModel):
    type: Literal["scroll"]
    direction: Literal["up", "down", "left", "right"]
    amount: int = Field(ge=1, le=100)
    x: float | None = Field(default=None, ge=0, le=Space)
    y: float | None = Field(default=None, ge=0, le=Space)
    unit: Literal["clicks", "pixels"] = "clicks"
    reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _unit_interval_alias(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        x, y = data.get("x"), data.get("y")
        if (
            isinstance(x, (int, float))
            and isinstance(y, (int, float))
            and not isinstance(x, bool)
            and not isinstance(y, bool)
            and 0 <= x <= 1
            and 0 <= y <= 1
        ):
            return {**data, "x": x * Space, "y": y * Space}
        return data


class DragAction(StrictModel):
    type: Literal["drag"]
    start: ScreenPoint = Field(alias="from")
    end: ScreenPoint = Field(alias="to")
    duration_ms: int = Field(default=300, ge=0, le=10000)
    button: Literal["left", "right", "middle"] = "left"
    reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _unit_interval_alias(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for key in ("from", "to"):
            point = out.get(key)
            if isinstance(point, dict):
                x, y = point.get("x"), point.get("y")
                if (
                    isinstance(x, (int, float))
                    and isinstance(y, (int, float))
                    and not isinstance(x, bool)
                    and not isinstance(y, bool)
                    and 0 <= x <= 1
                    and 0 <= y <= 1
                ):
                    out[key] = {**point, "x": x * Space, "y": y * Space}
        return out


class WaitAction(StrictModel):
    type: Literal["wait"]
    duration_ms: int = Field(ge=0, le=30000)
    reason: str | None = None


class OverlayShape(StrictModel):
    kind: Literal["reticle", "box", "circle", "arrow", "label"]
    x: float = Field(ge=0, le=Space)
    y: float = Field(ge=0, le=Space)
    width: float = Field(default=0, ge=0, le=Space)
    height: float = Field(default=0, ge=0, le=Space)
    radius: float = Field(default=0, ge=0, le=Space)
    to: ScreenPoint | None = None
    text: str | None = None
    color: str = "#00E5FF"
    stroke_width: int = Field(default=3, ge=1, le=20)


class DrawOverlayAction(StrictModel):
    type: Literal["draw_overlay"]
    shapes: list[OverlayShape] = Field(min_length=1, max_length=20)
    duration_ms: int = Field(default=2000, ge=0, le=60000)
    status: str | None = None
    reason: str | None = None


class DoneAction(StrictModel):
    type: Literal["done"]
    success: bool = True
    summary: str = ""


Action = Annotated[
    Union[
        ClickAction,
        DoubleClickAction,
        RightClickAction,
        TypeAction,
        HotkeyAction,
        ScrollAction,
        DragAction,
        WaitAction,
        DrawOverlayAction,
        DoneAction,
    ],
    Field(discriminator="type"),
]

ACTION_TYPES: tuple[str, ...] = (
    "click",
    "double_click",
    "right_click",
    "type",
    "hotkey",
    "scroll",
    "drag",
    "wait",
    "draw_overlay",
    "done",
)

ACTION_MODELS: dict[str, type[StrictModel]] = {
    "click": ClickAction,
    "double_click": DoubleClickAction,
    "right_click": RightClickAction,
    "type": TypeAction,
    "hotkey": HotkeyAction,
    "scroll": ScrollAction,
    "drag": DragAction,
    "wait": WaitAction,
    "draw_overlay": DrawOverlayAction,
    "done": DoneAction,
}


class AgentTurn(StrictModel):
    thinking: str = ""
    status: str = ""
    actions: list[Action] = Field(default_factory=list, max_length=16)


class SchemaValidationError(ValueError):
    """Raised when a provider response does not conform to the action schema."""


def _scale_point_fields(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    x, y = data.get("x"), data.get("y")
    if (
        isinstance(x, (int, float))
        and isinstance(y, (int, float))
        and not isinstance(x, bool)
        and not isinstance(y, bool)
        and 0 <= x <= 1
        and 0 <= y <= 1
    ):
        return {**data, "x": x * Space, "y": y * Space}
    return data


def _strip_nulls(node: Any) -> Any:
    """Drop explicit nulls so structured-output schemas can mark optionals nullable."""
    if isinstance(node, dict):
        return {key: _strip_nulls(value) for key, value in node.items() if value is not None}
    if isinstance(node, list):
        return [_strip_nulls(item) for item in node]
    return node


def parse_turn(payload: str | dict[str, Any]) -> AgentTurn:
    """Parse and strictly validate a provider response into an AgentTurn."""
    if isinstance(payload, str):
        text = _FENCE.sub("", payload.strip()).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SchemaValidationError(f"Response is not valid JSON: {exc}") from exc
    else:
        data = payload
    if not isinstance(data, dict):
        raise SchemaValidationError("Response root must be a JSON object")
    try:
        return AgentTurn.model_validate(_strip_nulls(data))
    except ValidationError as exc:
        raise SchemaValidationError(f"Invalid action schema: {exc}") from exc


def _resolve_refs(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            ref = node["$ref"].rsplit("/", 1)[-1]
            return _resolve_refs(defs[ref], defs)
        return {k: _resolve_refs(v, defs) for k, v in node.items() if k != "$defs"}
    if isinstance(node, list):
        return [_resolve_refs(item, defs) for item in node]
    return node


def tool_parameters() -> dict[str, Any]:
    """Provider-neutral JSON Schema for the one-shot ``submit_actions`` tool.

    Uses ``anyOf`` (rather than ``oneOf``) for maximum compatibility with
    OpenAI Structured Outputs, Anthropic tool use, Gemini responseSchema, and
    Ollama tools.
    """
    turn_schema = AgentTurn.model_json_schema()
    defs = turn_schema.get("$defs", {})
    branches: list[dict[str, Any]] = []
    for name in ACTION_TYPES:
        raw = _resolve_refs(ACTION_MODELS[name].model_json_schema(), defs)
        raw.pop("title", None)
        raw.setdefault("additionalProperties", False)
        # Providers that reject non-nullable optional fields despite defaults.
        for prop in raw.get("properties", {}).values():
            if isinstance(prop, dict) and "anyOf" in prop:
                types = [p.get("type") for p in prop["anyOf"] if isinstance(p, dict) and p.get("type") != "null"]
                if len(types) == 1 and len(prop["anyOf"]) == 2:
                    prop.pop("anyOf")
                    prop["type"] = types[0]
        branches.append(raw)
    actions_schema = {
        "type": "array",
        "description": "Ordered list of actions to execute on the desktop.",
        "items": {"anyOf": branches},
    }
    return {
        "type": "object",
        "properties": {
            "thinking": {
                "type": "string",
                "description": "Short plain-language description of what you see and intend to do.",
            },
            "status": {
                "type": "string",
                "description": "Short status line shown in the overlay HUD.",
            },
            "actions": actions_schema,
        },
        "required": ["actions"],
        "additionalProperties": False,
    }


def tool_definition(name: str = "submit_actions") -> dict[str, Any]:
    """OpenAI/Anthropic/Ollama-compatible tool definition."""
    return {
        "name": name,
        "description": "Submit the next desktop actions to execute.",
        "parameters": tool_parameters(),
    }
