"""Lancuch kodeka MSE (avc1.../hvc1...) z wyniku `ffprobe -show_data` (extradata) - do passthrough wideo w przegladarce."""
import json, re


def codec_from_probe(data):
    streams = json.loads(data)["streams"]
    if not streams:
        raise RuntimeError("ffprobe returned no video stream")
    stream = streams[0]
    name = stream.get("codec_name", "").lower()
    extra = bytearray()
    for line in stream.get("extradata", "").splitlines():
        if ":" not in line:
            continue
        words = line.split(":", 1)[1].split("  ", 1)[0].split()
        try:
            extra.extend(bytes.fromhex("".join(words)))
        except ValueError:
            continue

    if name == "h264":
        if len(extra) >= 4 and extra[0] == 1:
            profile = extra[1:4]
        else:
            profile = None
            for marker in re.finditer(b"\x00\x00(?:\x00)?\x01", extra):
                pos = marker.end()
                nal = extra[pos:]
                if len(nal) >= 4 and nal[0] & 0x1F == 7:
                    profile = nal[1:4]
                    break
        if profile is None:
            raise RuntimeError("ffprobe did not return H.264 SPS codec parameters")
        return "avc1.%02X%02X%02X" % tuple(profile)

    if name == "hevc":
        if len(extra) >= 13 and extra[0] == 1:
            profile_byte = extra[1]
            compatibility = int.from_bytes(extra[2:6], "big")
            constraints = int.from_bytes(extra[6:12], "big")
            level = extra[12]
        else:
            nal = None
            markers = list(re.finditer(b"\x00\x00(?:\x00)?\x01", extra))
            for i, marker in enumerate(markers):
                start = marker.end()
                end = markers[i + 1].start() if i + 1 < len(markers) else len(extra)
                candidate = extra[start:end]
                if len(candidate) >= 3 and (candidate[0] >> 1) & 0x3F == 33:
                    nal = candidate
                    break
            if nal is None:
                raise RuntimeError("ffprobe did not return HEVC SPS codec parameters")

            rbsp = bytearray()
            zeros = 0
            for byte in nal[2:]:
                if zeros == 2 and byte == 3:
                    zeros = 0
                    continue
                rbsp.append(byte)
                zeros = zeros + 1 if byte == 0 else 0

            bit = 8
            def read_bits(count):
                nonlocal bit
                value = 0
                for _ in range(count):
                    if bit >= len(rbsp) * 8:
                        raise RuntimeError("truncated HEVC SPS profile")
                    value = (value << 1) | ((rbsp[bit // 8] >> (7 - bit % 8)) & 1)
                    bit += 1
                return value

            profile_space = read_bits(2)
            tier = read_bits(1)
            profile_idc = read_bits(5)
            compatibility = read_bits(32)
            constraints = read_bits(48)
            level = read_bits(8)
            profile_byte = (profile_space << 6) | (tier << 5) | profile_idc

        profile_space = profile_byte >> 6
        tier = (profile_byte >> 5) & 1
        profile_idc = profile_byte & 0x1F
        compatibility = int(f"{compatibility:032b}"[::-1], 2)
        constraint_hex = f"{constraints:012X}"
        while constraint_hex.endswith("00"):
            constraint_hex = constraint_hex[:-2]
        space = ("", "A", "B", "C")[profile_space]
        suffix = "." + constraint_hex if constraint_hex else ""
        return "hvc1.%s%d.%d.%s%d%s" % (
            space, profile_idc, compatibility, "H" if tier else "L", level, suffix)

    raise RuntimeError("unsupported camera video codec: %s" % (name or "unknown"))
