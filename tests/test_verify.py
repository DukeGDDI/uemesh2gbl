from glbbuilder import EXPECT_CM, POS, TRIS, build_glb

from ue_mesh_to_glb.core.models import VerifyStatus
from ue_mesh_to_glb.core.verify import GlbError, parse_glb, verify_glb


def write(tmp_path, data, name="t.glb"):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_valid_glb_verifies(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, expected_triangles=2, expected_bounds_cm=EXPECT_CM)
    assert r.status == VerifyStatus.VERIFIED, r.problems
    assert r.triangles == 2
    assert sorted(round(x) for x in r.bounds_cm) == [100, 200, 300]


def test_bounds_compare_ignores_axis_order(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, 2, (300.0, 100.0, 200.0))
    assert r.status == VerifyStatus.VERIFIED


def test_out_of_range_index_is_mismatch(tmp_path):
    p = write(tmp_path, build_glb(POS, [0, 1, 2, 0, 2, 9]))
    r = verify_glb(p, 2, EXPECT_CM)
    assert r.status == VerifyStatus.MISMATCH
    assert any("out of range" in x for x in r.problems)


def test_truncated_file_is_mismatch(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS, truncate_by=10))
    r = verify_glb(p, 2, EXPECT_CM)
    assert r.status == VerifyStatus.MISMATCH
    assert any("truncated" in x for x in r.problems)


def test_bad_header_length(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS, bad_total=True))
    assert verify_glb(p).status == VerifyStatus.MISMATCH


def test_not_a_glb(tmp_path):
    p = write(tmp_path, b"hello world, this is not a glb file at all")
    r = verify_glb(p)
    assert r.status == VerifyStatus.MISMATCH


def test_triangle_count_mismatch(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, expected_triangles=5, expected_bounds_cm=EXPECT_CM)
    assert r.status == VerifyStatus.MISMATCH
    assert "triangle count 2" in r.problems[0]


def test_triangle_count_mismatch_on_nanite_is_warning(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, expected_triangles=5, expected_bounds_cm=EXPECT_CM, nanite=True)
    assert r.status == VerifyStatus.WARNING


def test_bounds_mismatch(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, 2, (100.0, 200.0, 350.0))
    assert r.status == VerifyStatus.MISMATCH
    assert any("bounds differ" in x for x in r.problems)


def test_bounds_within_tolerance(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, 2, (100.05, 200.0, 300.2))
    assert r.status == VerifyStatus.VERIFIED, r.problems


def test_missing_minmax_computed_from_data(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS, with_minmax=False))
    r = verify_glb(p, 2, EXPECT_CM)
    assert r.status == VerifyStatus.VERIFIED


def test_uint32_indices(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS, index_fmt="I"))
    assert verify_glb(p, 2, EXPECT_CM).status == VerifyStatus.VERIFIED


def test_unknown_expectations_noted_not_failed(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p)
    assert r.status == VerifyStatus.VERIFIED and len(r.notes) == 2


def test_missing_file(tmp_path):
    assert verify_glb(tmp_path / "nope.glb").status == VerifyStatus.MISMATCH


def test_parse_glb_roundtrip():
    doc, blob = parse_glb(build_glb(POS, TRIS))
    assert doc["accessors"][0]["count"] == 4 and len(blob) > 0


def test_parse_glb_too_short():
    import pytest
    with pytest.raises(GlbError):
        parse_glb(b"glTF")


def test_bounds_diff_on_simplified_nanite_fallback_is_warning(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, 2, (100.0, 200.0, 350.0), nanite=True, fallback_simplified=True, source_triangles=40)
    assert r.status == VerifyStatus.WARNING
    assert any("simplified Nanite fallback" in x for x in r.problems)
    assert any("source mesh has 40" in n for n in r.notes)


def test_bounds_diff_on_non_simplified_nanite_is_still_mismatch(tmp_path):
    p = write(tmp_path, build_glb(POS, TRIS))
    r = verify_glb(p, 2, (100.0, 200.0, 350.0), nanite=True, fallback_simplified=False)
    assert r.status == VerifyStatus.MISMATCH


def test_index_corruption_is_mismatch_even_for_simplified_fallback(tmp_path):
    p = write(tmp_path, build_glb(POS, [0, 1, 2, 0, 2, 9]))
    r = verify_glb(p, 2, EXPECT_CM, nanite=True, fallback_simplified=True, source_triangles=40)
    assert r.status == VerifyStatus.MISMATCH


def test_meshinfo_fallback_simplified():
    from ue_mesh_to_glb.core.models import MeshInfo
    assert MeshInfo("/Game/a", "a", triangles=673, nanite=True, source_triangles=4736).fallback_simplified
    assert not MeshInfo("/Game/a", "a", triangles=176, nanite=True, source_triangles=176).fallback_simplified
    assert not MeshInfo("/Game/a", "a", triangles=673, nanite=False, source_triangles=4736).fallback_simplified
    assert not MeshInfo("/Game/a", "a", triangles=673, nanite=True).fallback_simplified


def test_position_bounds(tmp_path):
    from ue_mesh_to_glb.core.verify import position_bounds
    p = write(tmp_path, build_glb(POS, TRIS))
    assert position_bounds(p) == ([0.0, 0.0, 0.0], [1.0, 2.0, 3.0])
    p2 = write(tmp_path, build_glb(POS, TRIS, with_minmax=False), "b.glb")
    assert position_bounds(p2) == ([0.0, 0.0, 0.0], [1.0, 2.0, 3.0])
    assert position_bounds(write(tmp_path, b"junk", "c.glb")) is None
    assert position_bounds(tmp_path / "missing.glb") is None
