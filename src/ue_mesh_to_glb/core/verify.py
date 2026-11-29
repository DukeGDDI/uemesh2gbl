"""Pure-Python GLB checker (no GPU, no third-party libraries).

Checks: header and chunk lengths, every index inside the vertex count, triangle count
against Unreal's LOD0 count, and bounds (x100) against Unreal's bounds in cm.
Bounds are compared as sorted extents, so the Z-up (Unreal) to Y-up (glTF) axis swap
does not matter.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

from .models import MeshInfo, VerifyResult, VerifyStatus

JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
BOUNDS_REL_TOL = 0.001  # 0.1 %
BOUNDS_ABS_TOL_CM = 0.1  # 1 mm

_COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


class GlbError(Exception):
    pass


def parse_glb(data: bytes) -> tuple[dict, bytes]:
    if len(data) < 20:
        raise GlbError(f"file too short ({len(data)} bytes) to be a GLB")
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise GlbError("missing 'glTF' magic: not a GLB file")
    if version != 2:
        raise GlbError(f"unsupported GLB version {version}")
    if total != len(data):
        raise GlbError(
            f"header says {total} bytes but the file has {len(data)} bytes"
            + (" (truncated)" if len(data) < total else "")
        )
    pos, doc, blob = 12, None, b""
    while pos < total:
        if pos + 8 > total:
            raise GlbError("incomplete chunk header")
        length, ctype = struct.unpack_from("<II", data, pos)
        pos += 8
        if pos + length > total:
            raise GlbError(f"chunk of {length} bytes runs past the end of the file")
        body = data[pos:pos + length]
        pos += length
        if ctype == JSON_CHUNK and doc is None:
            try:
                doc = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                raise GlbError(f"JSON chunk is not valid: {e}") from e
        elif ctype == BIN_CHUNK and not blob:
            blob = body
    if doc is None:
        raise GlbError("no JSON chunk")
    return doc, blob


def _read_accessor(doc: dict, blob: bytes, idx: int) -> tuple[list, int, int]:
    """Return (flat values, count, ncomp)."""
    try:
        acc = doc["accessors"][idx]
        fmt, size = _COMP[acc["componentType"]]
        ncomp = _NCOMP[acc["type"]]
        count = int(acc["count"])
    except (KeyError, IndexError, TypeError) as e:
        raise GlbError(f"accessor {idx} is malformed ({e!r})") from e
    if "bufferView" not in acc:
        return [0] * (count * ncomp), count, ncomp
    try:
        bv = doc["bufferViews"][acc["bufferView"]]
    except (KeyError, IndexError, TypeError) as e:
        raise GlbError(f"accessor {idx} points at a missing bufferView") from e
    if bv.get("buffer", 0) != 0:
        raise GlbError("external buffers are not supported")
    start = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    elem = size * ncomp
    stride = int(bv.get("byteStride") or elem)
    last = start + (count - 1) * stride + elem if count else start
    if last > len(blob) or start > len(blob):
        raise GlbError(f"accessor {idx} reads past the end of the binary data (needs {last}, have {len(blob)})")
    if stride == elem:
        vals = list(struct.unpack_from(f"<{count * ncomp}{fmt}", blob, start))
    else:
        vals = []
        for i in range(count):
            vals.extend(struct.unpack_from(f"<{ncomp}{fmt}", blob, start + i * stride))
    return vals, count, ncomp


def _expected_ok(tri_a: int | None, tri_b: int | None) -> bool:
    return tri_a is None or tri_b is None or tri_a == tri_b


def verify_glb(
    path: str | Path,
    expected_triangles: int | None = None,
    expected_bounds_cm: tuple[float, float, float] | None = None,
    nanite: bool = False,
    fallback_simplified: bool = False,
    source_triangles: int | None = None,
) -> VerifyResult:
    problems: list[str] = []
    notes: list[str] = []
    warnings: list[str] = []
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        return VerifyResult(VerifyStatus.MISMATCH, problems=[f"cannot read GLB: {e}"])
    try:
        doc, blob = parse_glb(data)
    except GlbError as e:
        return VerifyResult(VerifyStatus.MISMATCH, problems=[f"invalid GLB: {e}"])

    triangles = 0
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    prims = 0
    try:
        for mi, mesh in enumerate(doc.get("meshes", [])):
            for pi, prim in enumerate(mesh.get("primitives", [])):
                prims += 1
                tag = f"mesh {mi} primitive {pi}"
                mode = prim.get("mode", 4)
                pos_idx = prim.get("attributes", {}).get("POSITION")
                if pos_idx is None:
                    problems.append(f"{tag}: no POSITION attribute")
                    continue
                positions, vcount, nc = _read_accessor(doc, blob, pos_idx)
                acc = doc["accessors"][pos_idx]
                mn, mx = acc.get("min"), acc.get("max")
                if mn and mx and len(mn) == 3 and len(mx) == 3:
                    pmin, pmax = list(mn), list(mx)
                else:
                    xs, ys, zs = positions[0::3], positions[1::3], positions[2::3]
                    pmin = [min(xs), min(ys), min(zs)] if xs else [0, 0, 0]
                    pmax = [max(xs), max(ys), max(zs)] if xs else [0, 0, 0]
                for i in range(3):
                    lo[i] = min(lo[i], pmin[i])
                    hi[i] = max(hi[i], pmax[i])
                if "indices" in prim:
                    idx_vals, icount, _ = _read_accessor(doc, blob, prim["indices"])
                    bad = [v for v in idx_vals if v >= vcount]
                    if bad:
                        problems.append(
                            f"{tag}: {len(bad)} of {icount} indices are out of range "
                            f"(largest {max(bad)}, vertex count {vcount})"
                        )
                else:
                    icount = vcount
                if mode == 4:
                    if icount % 3:
                        problems.append(f"{tag}: index count {icount} is not a multiple of 3")
                    triangles += icount // 3
                else:
                    notes.append(f"{tag}: primitive mode {mode} is not triangles; not counted")
    except GlbError as e:
        problems.append(f"invalid GLB: {e}")
    except (KeyError, IndexError, TypeError, struct.error) as e:
        problems.append(f"invalid GLB structure: {e!r}")

    if prims == 0 and not problems:
        problems.append("GLB contains no mesh primitives")

    bounds_cm = None
    if all(h >= l for l, h in zip(lo, hi)) and prims:
        bounds_cm = tuple((h - l) * 100.0 for l, h in zip(lo, hi))

    if any(n.get("scale") not in (None, [1, 1, 1], [1.0, 1.0, 1.0]) or "matrix" in n for n in doc.get("nodes", [])):
        notes.append("a node carries scale/matrix; measured bounds ignore node transforms")

    if not problems:
        if expected_triangles is None:
            notes.append("Unreal triangle count unknown; triangle check skipped")
        elif triangles != expected_triangles:
            msg = f"triangle count {triangles} differs from Unreal LOD0 count {expected_triangles}"
            (warnings if nanite else problems).append(msg + (" (Nanite mesh: Unreal exports fallback geometry)" if nanite else ""))
        if expected_bounds_cm is None:
            notes.append("Unreal bounds unknown; bounds check skipped")
        elif bounds_cm is not None:
            for got, want in zip(sorted(bounds_cm), sorted(expected_bounds_cm)):
                if abs(got - want) > max(BOUNDS_ABS_TOL_CM, BOUNDS_REL_TOL * abs(want)):
                    msg = ("bounds differ: GLB extents x100 = "
                           f"{[round(x, 2) for x in sorted(bounds_cm)]} cm vs Unreal "
                           f"{[round(x, 2) for x in sorted(expected_bounds_cm)]} cm")
                    if fallback_simplified:
                        warnings.append(msg + " (expected: Unreal's bounds are of the full-detail source mesh, "
                                        "the export is the simplified Nanite fallback)")
                    else:
                        problems.append(msg)
                    break
    if fallback_simplified:
        notes.append(f"Nanite fallback exported: {triangles} triangles; the full-detail source mesh has "
                     f"{source_triangles if source_triangles is not None else '?'}")

    if problems:
        status = VerifyStatus.MISMATCH
    elif warnings:
        status = VerifyStatus.WARNING
    else:
        status = VerifyStatus.VERIFIED
    return VerifyResult(status, triangles, bounds_cm, problems + warnings, notes)


def verify_mesh(path: str | Path, mesh: MeshInfo) -> VerifyResult:
    return verify_glb(path, mesh.triangles, mesh.bounds_cm, mesh.nanite,
                      fallback_simplified=mesh.fallback_simplified, source_triangles=mesh.source_triangles)


def position_bounds(path: str | Path) -> tuple[list[float], list[float]] | None:
    """(min, max) corners of all mesh positions in the GLB, in its own units (metres, Y-up). None if unreadable."""
    try:
        doc, blob = parse_glb(Path(path).read_bytes())
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        for mesh in doc.get("meshes", []):
            for prim in mesh.get("primitives", []):
                idx = prim.get("attributes", {}).get("POSITION")
                if idx is None:
                    continue
                acc = doc["accessors"][idx]
                mn, mx = acc.get("min"), acc.get("max")
                if not (mn and mx and len(mn) == 3 and len(mx) == 3):
                    vals, _, _ = _read_accessor(doc, blob, idx)
                    mn = [min(vals[k::3]) for k in range(3)]
                    mx = [max(vals[k::3]) for k in range(3)]
                for k in range(3):
                    lo[k] = min(lo[k], float(mn[k]))
                    hi[k] = max(hi[k], float(mx[k]))
        if lo[0] == float("inf"):
            return None
        return lo, hi
    except (OSError, GlbError, KeyError, IndexError, TypeError, ValueError, struct.error):
        return None
