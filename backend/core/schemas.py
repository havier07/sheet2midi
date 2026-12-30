from datetime import UTC, datetime
from enum import StrEnum
from fractions import Fraction
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    model_validator,
)


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ErrorCode(StrEnum):
    E101_UNSUPPORTED_FORMAT = "E101"
    E102_UPLOAD_TOO_LARGE = "E102"
    E103_ARCHIVE_BOMB = "E103"
    E104_UNSAFE_XML = "E104"
    E105_TOO_MANY_PAGES = "E105"
    E106_UPLOAD_MISMATCH = "E106"
    E201_INVALID_IMAGE = "E201"
    E202_LOW_RESOLUTION = "E202"
    E203_EMPTY_IMAGE = "E203"
    E301_OMR_FAILED = "E301"
    E302_OMR_TIMEOUT = "E302"
    E303_ENGINE_UNAVAILABLE = "E303"
    E311_OMR_TIMEOUT = "E311"
    E312_OMR_CRASH = "E312"
    E401_INVALID_SCORE = "E401"
    E402_ID_BRIDGE_FAILED = "E402"
    E403_ROUND_TRIP_FAILED = "E403"
    E404_VERSION_CONFLICT = "E404"
    E405_POLYMETER = "E405"
    E501_BUDGET_EXCEEDED = "E501"
    E502_RATE_LIMITED = "E502"
    E503_WEBHOOK_SSRF_BLOCKED = "E503"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def nfc(value):
    return normalize("NFC", value) if isinstance(value, str) else value


Text = Annotated[str, BeforeValidator(nfc)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class StructuredError(Model):
    code: ErrorCode
    message: Text
    retryable: bool = False
    subcode: Text = ""
    stage: Text = "request"
    user_message: Text = ""
    user_action: Text = "Kiểm tra tệp nguồn và thử lại."
    technical_detail: Text = ""
    context: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def complete(self):
        # Keep the S3 message field and old SQLite payloads readable.
        self.user_message = self.user_message or self.message
        self.subcode = self.subcode or self.code.name
        return self


class Job(Model):
    job_id: str
    original_filename: Text = ""
    content_hash: Sha256
    score_version: PositiveInt = 1
    status: JobStatus = JobStatus.QUEUED
    updated_at: datetime
    error: StructuredError | None = None


class StageEstimate(Model):
    stage: Text
    label: Text
    estimated_seconds: float = Field(ge=0)
    elapsed_seconds: float = Field(ge=0)
    status: Literal["pending", "running", "completed", "failed", "cancelled"]


class ProgressEvent(Model):
    seq_id: PositiveInt | None = None
    job_id: str
    status: JobStatus
    stage: str = ""
    progress: int = Field(ge=0, le=100)
    message: Text = ""
    error: StructuredError | None = None
    total_estimated_seconds: float = Field(default=0, ge=0)
    eta_seconds: float = Field(default=0, ge=0)
    elapsed_seconds: float = Field(default=0, ge=0)
    stage_estimates: list[StageEstimate] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def exact_fraction(value) -> Fraction:
    if type(value) not in (str, int, Fraction):
        raise ValueError("Expected an exact fraction, e.g. 1/7")
    try:
        result = Fraction(value)
    except ZeroDivisionError as exc:
        raise ValueError("Zero denominator") from exc
    if result < 0:
        raise ValueError("Negative score time")
    return result


ScoreTime = Annotated[Fraction, BeforeValidator(exact_fraction)]


class VisualSegment(Model):
    musicxml_note_id: Text
    mei_xml_id: Text
    measure_seq_idx: NonNegativeInt
    onset_fraction: ScoreTime
    duration_fraction: ScoreTime
    start_tick: NonNegativeInt | None = None
    end_tick: NonNegativeInt | None = None
    start_ms: float | None = Field(default=None, ge=0)
    end_ms: float | None = Field(default=None, ge=0)


class SyncNote(VisualSegment):
    mei_syl_id: Text | None = None
    part_idx: NonNegativeInt
    staff_num: PositiveInt
    per_staff_layer_rank: PositiveInt
    is_grace: bool = False
    grace_seq_idx: NonNegativeInt = 0
    is_rest: bool = False
    pitch_or_unpitched_key: int | None = Field(default=None, ge=0, le=127)
    chord_pitch_rank: NonNegativeInt = 0
    channel_abs: NonNegativeInt
    microtone_cents: float = 0
    start_tick: NonNegativeInt
    end_tick: NonNegativeInt
    start_ms: float = Field(ge=0)
    end_ms: float = Field(ge=0)
    tied_visual_segments: list[VisualSegment] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_order(self):
        if self.end_tick < self.start_tick or self.end_ms < self.start_ms:
            raise ValueError("End precedes start")
        return self


class TempoChange(Model):
    tick: NonNegativeInt
    us_per_qn: int = Field(ge=60_000, le=16_777_215)


class SyncInterval(Model):
    start_tick: NonNegativeInt
    end_tick: NonNegativeInt
    start_ms: float = Field(ge=0)
    end_ms: float = Field(ge=0)


class SyncEvent(SyncInterval):
    part_id: Text
    port: int = Field(ge=0, le=127)
    channel: int = Field(ge=0, le=15)
    channel_abs: NonNegativeInt
    pitch: int = Field(ge=0, le=127)
    velocity: int = Field(ge=1, le=127)
    program: int = Field(ge=0, le=127)
    musicxml_note_id: Text | None
    mei_xml_id: Text | None
    repeat_pass: PositiveInt
    is_harmony: bool
    tied_visual_segments: list[VisualSegment] = Field(default_factory=list)


class SyncLyric(SyncInterval):
    event_idx: NonNegativeInt
    lyric_id: Text
    musicxml_note_id: Text
    mei_xml_id: Text
    mei_syl_id: Text
    verse: NonNegativeInt
    text: Text
    line_role: Literal["primary", "romanization", "translation"]


class SyncMapRoot(Model):
    version: Literal["2.1"] = "2.1"
    score_version: PositiveInt
    ppqn: Literal[960, 1680, 3360] = 960
    mei_id_to_page: dict[Text, PositiveInt]
    tempo_map: list[TempoChange] = Field(default_factory=list)
    notes: list[SyncNote] = Field(default_factory=list)
    events: list[SyncEvent] = Field(default_factory=list)
    lyrics: list[SyncLyric] = Field(default_factory=list)
    musicxml_to_mei: dict[Text, Text] = Field(default_factory=dict)
    lyric_id_to_mei_syl_id: dict[Text, Text] = Field(default_factory=dict)
    mei_syl_id_to_lyric_id: dict[Text, Text] = Field(default_factory=dict)
    warnings: list[Text] = Field(default_factory=list)
