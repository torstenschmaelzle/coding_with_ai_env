import pytest

from env.artefacts.ids import IdAllocator, is_handle, is_id


@pytest.mark.req("ENV-06")
def test_allocator_counts_per_prefix_with_three_digits():
    alloc = IdAllocator({})
    assert [alloc.next("REQ"), alloc.next("REQ"), alloc.next("UC")] == ["REQ-001", "REQ-002", "UC-001"]
    assert alloc.counters == {"REQ": 2, "UC": 1}


@pytest.mark.req("ENV-06")
def test_allocator_continues_from_stored_counters():
    assert IdAllocator({"CLS": 41}).next("CLS") == "CLS-042"


def test_unknown_prefix_rejected():
    with pytest.raises(ValueError):
        IdAllocator({}).next("XYZQ1")


def test_id_and_handle_recognition():
    assert is_id("REQ-004") and is_id("ACTV-012") and is_id("REQ-1000")
    assert not is_id("REQ-4") and not is_id("req-004") and not is_id("REQ-004 extra")
    assert is_handle("$c1") and is_handle("$new_class") and not is_handle("c1") and not is_handle("$")
