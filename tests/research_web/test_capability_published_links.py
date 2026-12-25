"""Published workflow preflight uses the original ordered Skill references."""

from copy import deepcopy

import pytest
from test_capabilities import candidate

from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.capabilities.models import CapabilityError


def test_published_workflow_links(tmp_path):
    catalog = CapabilityCatalog(tmp_path)
    a = catalog.create(candidate())["id"]
    b = catalog.create(candidate(name="补充", slug="other"))["id"]
    for cid in (a, b):
        catalog.publish(cid)
    value = candidate(name="核验", slug="links")
    step = {"title": "检查", "instruction": "核对材料"}
    value.update(
        kind="workflow",
        instructions="",
        steps=[dict(step, skill_id=a), step, dict(step, skill_id=b), dict(step, skill_id=a)],
    )
    flow = catalog.create(value)["id"]
    catalog.publish(flow)
    release = catalog.row(flow)["versions"]["1"]
    original = deepcopy(release["bindings"])
    first, second, last = original
    assert [x["id"] for x in original] == [a, b, a]
    assert catalog.data_readiness(flow, {})["admitted"]
    assert catalog.selection(flow, 1)["bindings"] == original
    for cid in (flow, a):
        assert catalog.selection(cid) == catalog.selection(cid, 1)
        for invalid in (True, 1.0, "1", 0, -1, 2):
            with pytest.raises(CapabilityError) as caught:
                catalog.selection(cid, invalid)
            assert caught.value.code == "version_conflict"
    for links in (
        original[:-1],
        [],
        [second, first, last],
        [*original, first],
        [dict(first, native_name="wrong"), second, last],
        [dict(first, version=True), second, last],
        [dict(first, version=1.0), second, last],
        [dict(first, id="unknown"), second, last],
        [None, second, last],
        None,
    ):
        release["bindings"] = deepcopy(links)
        assert_conflict(catalog, flow)
        assert release["bindings"] == links
    release.pop("bindings")
    assert_conflict(catalog, flow)
    release["bindings"] = original
    assert catalog.data_readiness(flow, {})["admitted"]
    catalog.transition(a, "disable")
    assert_conflict(catalog, flow, "blocked_dependencies")
    catalog.transition(a, "enable")
    assert catalog.data_readiness(flow, {})["admitted"]
    catalog.edit(a, candidate())
    catalog.publish(a)
    assert_conflict(catalog, flow)
    catalog.transition(a, "rollback", 1)
    assert catalog.selection(flow)["bindings"] == original
    assert catalog.data_readiness(flow, {})["admitted"]
    value["steps"] = [step]
    catalog.edit(flow, value)
    assert catalog.selection(flow, 1)["bindings"] == original
    assert catalog.data_readiness(flow, {})["admitted"]
    catalog.publish(flow)
    assert catalog.selection(flow, 2)["bindings"] == []
    assert catalog.data_readiness(flow, {})["admitted"]


def assert_conflict(catalog, flow, selection_code="linked_version_conflict"):
    result = catalog.data_readiness(flow, {})
    assert result == {
        "status": "unavailable",
        "admitted": False,
        "missing": [{"code": "linked_version_conflict"}],
        "omitted_sections": [],
    }, result
    with pytest.raises(CapabilityError) as caught:
        catalog.selection(flow, 1)
    assert caught.value.code == selection_code


def test_real_workflow_native_files(tmp_path):
    catalog = CapabilityCatalog(tmp_path)
    cid = catalog.create(candidate())["id"]
    catalog.publish(cid)
    value = candidate(name="原生核验", slug="native-check")
    step = {"title": "核验", "instruction": "核对材料", "skill_id": cid}
    value.update(kind="workflow", instructions="", steps=[step, step])
    flow = catalog.create(value)["id"]
    catalog.publish(flow)
    selection = catalog.selection(flow)
    for member in (selection, selection["bindings"][0]):
        native = catalog.native_root / member["native_name"] / "SKILL.md"
        original = native.read_bytes()
        assert original and catalog.data_readiness(flow, {})["admitted"]
        native.unlink()
        for replacement in (None, original + b"changed"):
            if replacement is not None:
                native.write_bytes(replacement)
            result = catalog.data_readiness(flow, {})
            assert not result["admitted"] and result["status"] == "unavailable"
            assert result["missing"] == [{"code": "native_package_unavailable"}]
            with pytest.raises(CapabilityError) as caught:
                catalog.selection(flow)
            assert caught.value.code == "native_package_unavailable"
        native.write_bytes(original)
        assert catalog.selection(flow) == selection
        assert catalog.data_readiness(flow, {})["admitted"]


def test_workflow_child_release_and_restart(tmp_path):
    catalog = CapabilityCatalog(tmp_path)
    child = catalog.create(candidate())["id"]
    catalog.publish(child)
    value = candidate(name="发布核对", slug="release-check")
    step = {"title": "核验", "instruction": "核对材料", "skill_id": child}
    value.update(kind="workflow", instructions="", steps=[step])
    flow = catalog.create(value)["id"]
    catalog.publish(flow)
    selection = catalog.selection(flow)
    versions = catalog.row(child)["versions"]
    original = versions.pop("1")
    assert_conflict(catalog, flow, "blocked_dependencies")
    for invalid in (
        dict(original, bindings=selection["bindings"]),
        dict(original, version=2),
        dict(original, version=True),
        dict(original, native_name=None),
    ):
        versions["1"] = invalid
        assert_conflict(catalog, flow, "blocked_dependencies")
    versions["1"] = original
    assert catalog.selection(flow) == selection
    catalog.row(flow)["versions"]["1"]["bindings"] = [None]
    catalog.save()
    reopened = CapabilityCatalog(tmp_path)
    assert_conflict(reopened, flow)
    assert reopened.row(flow)["versions"]["1"]["bindings"] == [None]
    assert reopened.selection(child)["version"] == 1
