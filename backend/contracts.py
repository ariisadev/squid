"""Types shared across pipeline stages. Local paths are trusted server paths."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

VideoStyle = Literal["cinematic", "energetic", "minimal", "documentary"]
Style = Literal["natural", "cinematic", "vibrant", "editorial", "monochrome"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class Crop(StrictModel):
    """Normalized bounds after clockwise rotation and straightening."""
    left: float = Field(ge=0, lt=1)
    top: float = Field(ge=0, lt=1)
    right: float = Field(gt=0, le=1)
    bottom: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.right - self.left < .049999 or self.bottom - self.top < .049999:
            raise ValueError("Crop must retain at least 5% of each dimension")
        return self


class Recipe(StrictModel):
    style: Style = "natural"
    exposure: float = Field(0, ge=-2, le=2)
    contrast: float = Field(1, ge=0, le=2)
    saturation: float = Field(1, ge=0, le=2)
    warmth: float = Field(0, ge=-1, le=1)
    tint: float = Field(0, ge=-1, le=1)
    highlights: float = Field(0, ge=-1, le=1)
    shadows: float = Field(0, ge=-1, le=1)
    whites: float = Field(0, ge=-1, le=1)
    blacks: float = Field(0, ge=-1, le=1)
    sharpness: float = Field(0, ge=0, le=1)
    denoise: float = Field(0, ge=0, le=1)
    rotation: Literal[0, 90, 180, 270] = 0
    straighten: float = Field(0, ge=-15, le=15)
    crop: Crop | None = None
    shadow_warmth: float = Field(0, ge=-1, le=1)
    highlight_warmth: float = Field(0, ge=-1, le=1)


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
    developed_raw: bool = False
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
    is_current: bool = False
    options: dict | None = None


class Selection(StrictModel):
    selected: bool | None


class Film(StrictModel):
    duration: Literal[15, 30, 60] = 30
    resolution: Literal["1920x1080", "1080x1920", "1080x1080", "1280x720"] = "1920x1080"
    fps: Literal[24, 30] = 30
    style: VideoStyle = Field("cinematic", validation_alias=AliasChoices("style", "video_style"))
    title: str | None = Field(None, max_length=100)
    subtitle: str | None = Field(None, max_length=150)
    closing: str | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def check_cards(self):
        for value in (self.title, self.subtitle, self.closing):
            if value and not value.strip():
                raise ValueError("Title card text cannot contain only whitespace")
        if self.subtitle and not self.title:
            raise ValueError("Enter a title before adding a subtitle")
        return self


class Export(Film):
    format: Literal["zip", "video"]
    music_id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")

    @model_validator(mode="after")
    def check_export(self):
        if self.format == "zip" and self.model_fields_set - {"format"}:
            raise ValueError("Movie options require video format")
        return self


class Turn(StrictModel):
    instruction: str = Field(max_length=500)
    explanation: str = Field(max_length=1000)


class Instruction(StrictModel):
    instruction: str = Field(min_length=1, max_length=500, pattern=r"\S")
    allow_ai: bool = False
    recipe: Recipe | None = None
    expected: Recipe | None = None
    history: list[Turn] = Field(default_factory=list, max_length=4)
    mode: Literal["assisted", "autonomous"] = "autonomous"
    batch: bool = False


class Grade(StrictModel):
    selection_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    adjustments: Recipe


class InstructionResult(Photo):
    proposed_recipe: Recipe
    applied: bool
    explanation: str
    grade: dict | None = None
    affected: int


class RecipeChange(Recipe):
    expected: Recipe | None = None
    reset: bool = False
    accept: bool = False


class Health(StrictModel):
    status: Literal["ok"]
    video: bool
    ai: bool
    provider: str
    styles: list[Style]
    video_styles: list[VideoStyle]
