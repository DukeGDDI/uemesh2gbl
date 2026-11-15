"""Build tiny GLB files by hand for verifier tests."""
import json
import struct


def build_glb(positions, indices, index_fmt="H", truncate_by=0, bad_total=False, with_minmax=True):
    pos_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
    idx_bytes = struct.pack(f"<{len(indices)}{index_fmt}", *indices)
    pad = (-len(idx_bytes)) % 4
    blob = pos_bytes + idx_bytes + b"\0" * pad
    ctype = {"H": 5123, "I": 5125, "B": 5121}[index_fmt]
    xs, ys, zs = zip(*positions)
    pos_acc = {"bufferView": 0, "componentType": 5126, "count": len(positions), "type": "VEC3"}
    if with_minmax:
        pos_acc["min"] = [min(xs), min(ys), min(zs)]
        pos_acc["max"] = [max(xs), max(ys), max(zs)]
    doc = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [pos_acc, {"bufferView": 1, "componentType": ctype, "count": len(indices), "type": "SCALAR"}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes)},
            {"buffer": 0, "byteOffset": len(pos_bytes), "byteLength": len(idx_bytes)},
        ],
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(doc).encode()
    js += b" " * ((-len(js)) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(blob), 0x004E4942) + blob
    total = 12 + len(body)
    header = b"glTF" + struct.pack("<II", 2, total + (7 if bad_total else 0))
    data = header + body
    return data[: len(data) - truncate_by] if truncate_by else data


# a 1 m x 2 m x 3 m box-ish: two triangles are enough for these tests
POS = [(0, 0, 0), (1, 0, 0), (1, 2, 0), (0, 2, 3)]
TRIS = [0, 1, 2, 0, 2, 3]
EXPECT_CM = (100.0, 200.0, 300.0)
