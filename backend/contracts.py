"""Types shared across pipeline stages. Local paths are trusted server paths."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Style = Literal["natural", "cinematic", "vibrant", "editorial", "monochrome"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class Recipe(StrictModel):
    style: Style = "natural"
    exposure: float = Field(0, ge=-2, le=2)
    contrast: float = Field(1, ge=0, le=2)
    saturation: float = Field(1, ge=0, le=2)
    warmth: float = Field(0, ge=-1, le=1)


class Analysis(StrictModel):
    mode: Literal["autonomous", "assisted"] = "autonomous"
    style: Style = "natural"
    target_count: int | None = Field(None, ge=1, le=500)
    preferences: str = Field("", max_length=500)
    allow_ai: bool = False
    auto_export: bool = False


@dataclass(frozen=True)
class Frame:
    id: str
    original: Path
    thumb: Path
    captured_at: str | None
    digest: str
    override: bool | None


class Insight(StrictModel):
    significance: float = Field(ge=0, le=1)
    moment: str = Field(max_length=100)
    style: Style | None = None


@dataclass
class Decision:
    metrics: dict[str, float]  # quality, sharpness, exposure and optional extra scores
    group: str
    recommended: bool
    reasons: list[str]
    unforced: bool | None = None


Progress = Callable[[str, float], None]  # stage, fraction within stage 0..1, raises on cancel


class CreateProject(StrictModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")


class Project(CreateProject):
    id: str
    created_at: str
    photo_count: int


class Photo(StrictModel):
    id: str
    project_id: str
    filename: str
    width: int
    height: int
    captured_at: str | None
    metrics: dict[str, float] | None = None
    group: str | None = None
    selected: bool = False
    recommended: bool = False
    override: bool | None = None
    reasons: list[str] = Field(default_factory=list)
    recipe: Recipe = Field(default_factory=Recipe)
    suggestion: Recipe | None = None
    manual: bool = False
    revisions: int = Field(0, ge=0, le=2)


class Record(Photo):
    digest: str
    automatic: Recipe = Field(default_factory=Recipe)


class Job(StrictModel):
    id: str
    project_id: str
    kind: Literal["analysis", "zip", "video"]
    status: Literal["queued", "running", "cancelling", "cancelled", "failed", "succeeded"]
    stage: str
    progress: int
    error: str | None = None
    download_url: str | None = None
    warnings: list[str] = Field(default_factory=list)


class Selection(StrictModel):
    selected: bool | None


class Export(StrictModel):
    format: Literal["zip", "video"]


class Instruction(StrictModel):
    instruction: str = Field(min_length=1, max_length=500, pattern=r"\S")
    allow_ai: bool = False


class RecipeChange(Recipe):
    reset: bool = False
    accept: bool = False


class Health(StrictModel):
    status: Literal["ok"]
    video: bool
    ai: bool
    styles: list[Style]
