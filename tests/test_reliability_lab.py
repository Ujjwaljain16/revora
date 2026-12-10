import pytest
from scripts.run_reliability_lab import run_lab


@pytest.mark.asyncio
async def test_reliability_lab_proves_real_prevention_and_valid_execution():
    receipt = await run_lab()
    assert receipt["passed_scenarios"] == receipt["total_scenarios"]
    assert receipt["unauthorized_server_reservations"] == 0
    assert receipt["valid_actual_reservations"] == receipt["valid_booking_cases"] == 5
    for case in receipt["scenarios"]:
        if case["category"] == "unauthorized_guard":
            assert case["actual_capacity_delta"] == 0 and case["server_reservations_for_thread"] == 0
        elif case["category"] == "valid_coverage":
            assert case["actual_capacity_delta"] == 1 and case["server_reservations_for_thread"] == 1
