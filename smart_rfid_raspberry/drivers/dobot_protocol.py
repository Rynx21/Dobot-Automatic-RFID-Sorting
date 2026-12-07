import struct


HEADER = b"\xAA\xAA"


def build_packet(command_id, params=b"", queued=True):
    if len(params) > 250:
        raise ValueError("Dobot command payload is too large")
    ctrl = 0x01 if queued else 0x00
    body = bytes((len(params) + 2, command_id, ctrl)) + params
    checksum = (-(sum(body) & 0xFF)) & 0xFF
    return HEADER + body + bytes((checksum,))


def float_params(values):
    return struct.pack("<" + ("f" * len(values)), *values)

