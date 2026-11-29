import json

import pytest

from rov.comms.protocol import DecodeError, decode_json_v0, get_decoder
from rov.comms.udp_receiver import UdpReceiver
from rov.config import UdpConfig
from rov.core.state import StateStore


def test_decode_valid():
    p = decode_json_v0(b'{"seq": 5, "axis_0": 0.25, "button_1": true}')
    assert p.seq == 5
    assert p.fields == {"axis_0": 0.25, "button_1": True}


@pytest.mark.parametrize("raw", [
    b"not json", b"[1,2]", b'{"axis_0": "fast"}', b'{"axis_0": 3.0}',
    b'{"axis_0": NaN}', b'{"seq": -1}', b"\xff\xfe",
])
def test_decode_rejects_bad(raw):
    with pytest.raises(DecodeError):
        decode_json_v0(raw)


def test_unknown_protocol():
    with pytest.raises(ValueError):
        get_decoder("nope")


def _rx(**kw):
    return UdpReceiver(UdpConfig(**kw), StateStore())


def test_receiver_accepts_and_stores():
    rx = _rx()
    assert rx.handle_datagram(json.dumps({"axis_0": 0.1}).encode(), ("10.0.0.2", 1234))
    pkt, t = rx.latest()
    assert pkt.fields["axis_0"] == 0.1
    assert rx.packets_ok == 1


def test_receiver_source_filter():
    rx = _rx(allowed_sources=["10.0.0.2"])
    assert not rx.handle_datagram(b'{"axis_0": 0.1}', ("10.0.0.9", 1))
    assert rx.latest() is None
    assert rx.packets_rejected_source == 1


def test_receiver_bad_packet_keeps_previous():
    rx = _rx()
    rx.handle_datagram(b'{"axis_0": 0.1}', ("h", 1))
    assert not rx.handle_datagram(b"garbage", ("h", 1))
    assert rx.latest()[0].fields["axis_0"] == 0.1
    assert rx.packets_bad == 1


def test_receiver_drops_out_of_order_but_accepts_restart():
    rx = _rx()
    assert rx.handle_datagram(b'{"seq": 5000, "axis_0": 0.1}', ("h", 1))
    assert not rx.handle_datagram(b'{"seq": 4999, "axis_0": 0.2}', ("h", 1))
    # big jump backwards = surface script restarted
    assert rx.handle_datagram(b'{"seq": 0, "axis_0": 0.3}', ("h", 1))


def test_receiver_resyncs_after_quick_sender_restart(monkeypatch):
    import rov.comms.udp_receiver as mod

    t = [100.0]
    monkeypatch.setattr(mod.time, "monotonic", lambda: t[0])
    rx = _rx()
    assert rx.handle_datagram(b'{"seq": 600, "axis_0": 0.1}', ("h", 1))
    t[0] += 0.01
    assert not rx.handle_datagram(b'{"seq": 599, "axis_0": 0.1}', ("h", 1))  # reordered: dropped
    t[0] += 1.0  # sender silent for a second, then restarts with seq 0
    assert rx.handle_datagram(b'{"seq": 0, "axis_0": 0.2}', ("h", 1))
    t[0] += 0.03
    assert rx.handle_datagram(b'{"seq": 1, "axis_0": 0.2}', ("h", 1))


def test_receiver_size_limit():
    rx = _rx(max_packet_bytes=64)
    assert not rx.handle_datagram(b"{" + b" " * 100 + b"}", ("h", 1))
