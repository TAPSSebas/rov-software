"""UDP packet decoders.

A decoder turns raw bytes from the surface PC into a flat ``dict`` of named
fields (``{"axis_0": -0.12, "button_3": True, ...}``). It knows nothing about
motors - mapping fields to motion axes happens in :mod:`rov.motors.input_mapping`.

IMPORTANT: the real format used by the existing surface controller script has
not been inspected yet. ``json_v0`` is a PROVISIONAL format (see
docs/PROTOCOL.md). When the existing script is available, add a decoder that
matches it byte-for-byte and select it with ``udp.protocol`` in the config.
The existing controller script must not have to change.
"""

from __future__ import annotations

import json
import math
from typing import Callable, Dict, Optional, Union

FieldValue = Union[float, bool]
Fields = Dict[str, FieldValue]


class DecodeError(ValueError):
    """Packet could not be decoded or failed validation. It is dropped."""


class DecodedPacket:
    __slots__ = ("fields", "seq")

    def __init__(self, fields: Fields, seq: Optional[int] = None) -> None:
        self.fields = fields
        self.seq = seq


Decoder = Callable[[bytes], DecodedPacket]
_DECODERS: Dict[str, Decoder] = {}


def register(name: str) -> Callable[[Decoder], Decoder]:
    def wrap(fn: Decoder) -> Decoder:
        _DECODERS[name] = fn
        return fn

    return wrap


def get_decoder(name: str) -> Decoder:
    try:
        return _DECODERS[name]
    except KeyError:
        raise ValueError(
            f"unknown UDP protocol '{name}'. Available: {', '.join(sorted(_DECODERS))}"
        ) from None


AXIS_LIMIT = 1.05  # tolerate small overshoot from controllers; clamped later


@register("json_v0")
def decode_json_v0(data: bytes) -> DecodedPacket:
    """PROVISIONAL: UTF-8 JSON object of named axes (numbers) and buttons (bool).

    Example::

        {"seq": 812, "axis_0": 0.0, "axis_1": -0.5, "axis_3": 0.2, "button_0": false}
    """
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DecodeError(f"not valid JSON: {exc}") from None
    if not isinstance(obj, dict):
        raise DecodeError("top level must be a JSON object")

    seq = obj.pop("seq", None)
    if seq is not None and (not isinstance(seq, int) or isinstance(seq, bool) or seq < 0):
        raise DecodeError("seq must be a non-negative integer")

    fields: Fields = {}
    for key, value in obj.items():
        if not isinstance(key, str) or len(key) > 32:
            raise DecodeError("bad field name")
        if isinstance(value, bool):
            fields[key] = value
        elif isinstance(value, (int, float)):
            f = float(value)
            if not math.isfinite(f) or abs(f) > AXIS_LIMIT:
                raise DecodeError(f"field {key} out of range: {value!r}")
            fields[key] = f
        else:
            raise DecodeError(f"field {key} has unsupported type")
    return DecodedPacket(fields, seq)
