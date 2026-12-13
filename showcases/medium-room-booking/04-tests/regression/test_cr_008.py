"""Regression test for CR-008 — the test of what this code ticket asked for."""

import pytest
import inspect
import app.booking_service


@pytest.mark.trace("TST-100")
def test_tst100_test_booking_service_refactor_no_duplica():
    """TST-100: reproduces CR-008."""
    validate_src = inspect.getsource(app.booking_service.BookingService.validate_slot)
    create_src = inspect.getsource(app.booking_service.BookingService.create_booking)
    assert "_booking_end" in validate_src and "_booking_end" in create_src and "A booking may last at most 2 hours" not in create_src  # bug check
