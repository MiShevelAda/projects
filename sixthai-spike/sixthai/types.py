"""Shared data contract. Every module imports these and nothing else from each other's internals.
All times are seconds (float) from the start of the recording."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

AU_KEYS = ["AU1", "AU2", "AU4", "AU6", "AU7", "AU9", "AU12", "AU12_asym",
           "AU14", "AU15", "AU23_24", "gaze_away"]

@dataclass
class Word:
    w: str
    start: float
    end: float

@dataclass
class Utterance:
    index: int
    speaker: str            # "S1", "S2", ...
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)

@dataclass
class VoiceFeat:
    utt_index: int
    pitch_mean: float | None     # Hz, None if unvoiced
    pitch_sd: float | None
    intensity_db: float | None
    rate_wps: float              # words per second
    latency_s: float | None      # silence since the previous utterance of a DIFFERENT speaker ended; None if none
    filled_pauses: int           # uh / um / hmm / er / ah / erm (English)

@dataclass
class FaceSeries:
    face_id: int
    t: np.ndarray                # (n,) frame times
    fps: float
    au: dict[str, np.ndarray]    # keys AU_KEYS, each (n,), NaN where no face
    box_h: np.ndarray            # (n,) face box height in px, NaN where no face
    conf: np.ndarray             # (n,)
    yaw: np.ndarray
    pitch: np.ndarray
    roll: np.ndarray
    # (n, len(face.FLOW_LANDMARKS), 2) pixel x, y of the landmarks the optical-flow spotter
    # needs (sixthai.flowspot), float32, NaN where no face. None on series made before
    # 2026-11-27 or without a video; the flow spotter then makes no events for this face.
    landmarks: np.ndarray | None = None

@dataclass
class BodySeries:
    face_id: int
    t: np.ndarray
    fps: float
    torso_size: np.ndarray       # shoulder width px / frame width, smaller = leaning back
    head_pitch: np.ndarray
    motion_energy: np.ndarray    # mean landmark displacement per frame
    wrist_face_dist: np.ndarray  # min wrist to nose distance / shoulder width

@dataclass
class Event:
    channel: Literal["face", "voice", "body"]
    kind: str                    # e.g. "AU4_micro", "AU12_no_AU6", "lean_back", "latency_up", "pitch_down"
    start: float
    end: float
    peak_z: float
    speaker: str                 # speaker label the event belongs to
    negative_leaning: bool
    weight: float = 1.0          # 0.5 for weak cues such as AU12 without AU6
    details: dict = field(default_factory=dict)

@dataclass
class Moment:
    utt_index: int
    start: float
    end: float
    quote: str
    kind: Literal["flagged", "control"]   # control = random moment used for blind comparison
    channels: list[str]                   # diverging channels, subset of face/voice/body
    confidence: Literal["high", "medium", "low"]
    score: float
    cues: list[str] = field(default_factory=list)   # plain-language observed movements, never emotions
    quality_flags: list[str] = field(default_factory=list)
    # Whether the optical-flow spotter took part, for the blind comparison with and without it.
    # Keys: "flow_on", "flow_event_in_window", "flagged_without_flow". Written only to the
    # sealed key and moments, never to the rating sheet.
    flow: dict = field(default_factory=dict)
