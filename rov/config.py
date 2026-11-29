"""Configuration loading and validation.

Load order (later overrides earlier, deep-merged):
    1. config/default.yaml   (committed, safe defaults)
    2. config/local.yaml     (git-ignored, per machine) - if it exists
    3. file given with --config or the ROV_CONFIG environment variable
    4. command-line overrides (e.g. --simulate)

Every value is validated by the pydantic models below, so a typo or an
out-of-range number stops the program at start-up instead of misbehaving
in the water.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"


class _Strict(BaseModel):
    """Base model: unknown keys are an error (catches typos in YAML)."""

    model_config = ConfigDict(extra="forbid")


class SystemConfig(_Strict):
    simulation: bool = True
    log_level: str = "INFO"
    log_dir: str = "logs"


class UdpConfig(_Strict):
    enabled: bool = True
    bind_host: str = "0.0.0.0"
    port: int = Field(5005, ge=1, le=65535)
    protocol: str = "json_v0"
    allowed_sources: List[str] = []
    max_packet_bytes: int = Field(2048, ge=64, le=65507)


class AxisMapping(_Strict):
    field: str
    invert: bool = False


class InputConfig(_Strict):
    axes: Dict[Literal["surge", "yaw", "heave"], AxisMapping]
    deadzone: float = Field(0.08, ge=0.0, lt=0.5)
    expo: float = Field(0.3, ge=0.0, le=1.0)
    buttons: Dict[str, Optional[str]] = {}


class ThrusterConfig(_Strict):
    surge: float = 0.0
    yaw: float = 0.0
    heave: float = 0.0
    invert: bool = False
    limit: float = Field(0.8, ge=0.0, le=1.0)


class FailsafeConfig(_Strict):
    mode: Literal["neutral", "vertical_hold"] = "neutral"
    vertical_output: float = Field(0.0, ge=-0.5, le=0.5)


class MotorConfig(_Strict):
    loop_hz: float = Field(50, ge=5, le=400)
    output_backend: str = "simulated"
    thrusters: Dict[str, ThrusterConfig]
    global_limit: float = Field(0.8, ge=0.0, le=1.0)
    slew_rate: float = Field(2.0, gt=0.0)
    timeout_s: float = Field(0.5, gt=0.0, le=5.0)
    failsafe: FailsafeConfig = FailsafeConfig()
    require_neutral_to_arm: bool = True
    neutral_threshold: float = Field(0.05, ge=0.0, le=0.3)

    @field_validator("thrusters")
    @classmethod
    def _need_thrusters(cls, v: Dict[str, ThrusterConfig]) -> Dict[str, ThrusterConfig]:
        if not v:
            raise ValueError("at least one thruster must be configured")
        return v


class ChannelConfig(_Strict):
    unit: str = ""
    min: float
    max: float
    stale_s: float = Field(1.0, gt=0.0)

    @model_validator(mode="after")
    def _range(self) -> "ChannelConfig":
        if self.min >= self.max:
            raise ValueError("min must be smaller than max")
        return self


class ProviderConfig(BaseModel):
    """A sensor provider. Extra keys are passed to the provider itself."""

    model_config = ConfigDict(extra="allow")
    name: str
    type: str


class DepthConfig(_Strict):
    water_density: float = Field(997.0, gt=900, lt=1100)
    surface_pressure: float = Field(101325.0, gt=50000, lt=150000)


class BatteryConfig(_Strict):
    chemistry: Optional[Literal["li-ion", "lipo", "lifepo4"]] = None
    cells: Optional[int] = Field(None, ge=1, le=16)


class SensorConfig(_Strict):
    poll_hz: float = Field(20, ge=1, le=200)
    channels: Dict[str, ChannelConfig]
    providers: List[ProviderConfig] = []
    depth: DepthConfig = DepthConfig()
    battery: BatteryConfig = BatteryConfig()


class PidConfig(_Strict):
    kp: float = 0.0
    ki: float = 0.0
    kd: float = 0.0
    output_limit: float = Field(1.0, gt=0.0, le=1.0)
    integral_limit: float = Field(0.5, ge=0.0, le=1.0)
    derivative_filter: float = Field(0.0, ge=0.0, lt=1.0)


class StabilizationConfig(_Strict):
    loop_hz: float = Field(20, ge=1, le=200)
    apply_in_simulation: bool = True
    depth_hold: PidConfig
    heading_hold: PidConfig
    input_filter_alpha: float = Field(0.4, gt=0.0, le=1.0)
    pilot_override_threshold: float = Field(0.15, ge=0.0, le=1.0)


class CameraConfig(_Strict):
    enabled: bool = True
    # auto = simulated pattern in simulation mode, real camera otherwise.
    # "opencv" lets you test a real USB camera on the dev PC in simulation mode.
    source: Literal["auto", "opencv", "simulated"] = "auto"
    device: Union[int, str] = 0
    width: int = Field(1280, ge=160, le=3840)
    height: int = Field(720, ge=120, le=2160)
    fps: int = Field(30, ge=1, le=120)
    jpeg_quality: int = Field(75, ge=10, le=100)
    reconnect_interval_s: float = Field(2.0, gt=0.0)


class WebConfig(_Strict):
    host: str = "0.0.0.0"
    port: int = Field(8000, ge=1, le=65535)
    telemetry_hz: float = Field(10, ge=1, le=50)
    history_seconds: int = Field(600, ge=10, le=7200)
    history_sample_hz: float = Field(2, gt=0, le=20)


class SimulationConfig(_Strict):
    start_depth: float = 0.5
    max_depth: float = 30.0
    vertical_thrust_accel: float = 0.6
    vertical_drag: float = 1.2
    net_buoyancy_accel: float = 0.03
    yaw_rate_max: float = 60.0
    yaw_response: float = 2.5
    surge_speed_max: float = 0.8
    sensor_noise: bool = True
    battery_nominal_v: float = 16.0
    battery_capacity_ah: float = 10.0
    battery_chemistry: Literal["li-ion", "lipo", "lifepo4"] = "li-ion"
    battery_cells: int = 4


class RovConfig(_Strict):
    system: SystemConfig = SystemConfig()
    udp: UdpConfig = UdpConfig()
    input: InputConfig
    motors: MotorConfig
    sensors: SensorConfig
    stabilization: StabilizationConfig
    camera: CameraConfig = CameraConfig()
    web: WebConfig = WebConfig()
    simulation: SimulationConfig = SimulationConfig()


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Return a new dict: ``override`` merged recursively into ``base``."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _read_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a mapping")
    return data


def load_config(
    extra_file: Optional[Union[str, Path]] = None,
    overrides: Optional[Dict[str, Any]] = None,
    use_local: bool = True,
) -> RovConfig:
    """Load, merge and validate the configuration."""
    data = _read_yaml(CONFIG_DIR / "default.yaml")

    local = CONFIG_DIR / "local.yaml"
    if use_local and local.exists():
        data = deep_merge(data, _read_yaml(local))

    extra = extra_file or os.environ.get("ROV_CONFIG")
    if extra:
        data = deep_merge(data, _read_yaml(Path(extra)))

    if overrides:
        data = deep_merge(data, overrides)

    return RovConfig.model_validate(data)
