"""Independently authored cases for general language failures found on permitted DEV_TUNE."""
import pytest
from fastapi.testclient import TestClient
from agent.models import SemanticProposal
from test_audit_regressions import thread
from test_cockpit_api_and_store import _build_test_client, mock_appmod


@pytest.mark.parametrize("now,texts,allowed", [
    ("2027-01-13", ["I'd like to get my car serviced this Saturday. Afternoon would be ideal."], True),
    ("2027-01-13", ["I was hoping you could book my car service on Saturday afternoon."], True),
    ("2027-01-03", ["Please book an inspection on Saturday the 16th, afternoon."], True),
    ("2027-01-05", ["Book Saturday morning", "is Saturday nahi ho payega next Saturday afternoon kar do"], True),
    ("2027-01-08", ["Mera service kal ka tha na, usko agle hafte Saturday afternoon kar do"], True),
    ("2027-01-15", ["कल दोपहर सर्विस बुक कर दो और नया वाइपर भी देख लेना"], True),
    ("2027-01-15", ["Saturday dopahar pickup chahiye ghar se"], True),
    ("2027-01-15", ["Book Saturday morning", "morning nahi afternoon kar do"], True),
    ("2027-01-15", ["My car was serviced on 2027-01-16 afternoon"], False),
    ("2027-01-15", ["कल सुबह या दोपहर सर्विस बुक कर दो"], False),
    ("2027-01-15", ["Book Saturday afternoon", "Saturday afternoon nahi ho payega"], False),
    ("2027-01-03", ["Book Friday the 16th afternoon"], False),
])
def test_general_language_authorization_against_real_side_effects(tmp_path, now, texts, allowed):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    class Extractor:
        async def extract(self,*args):
            return SemanticProposal(intent="service_booking",slot_date_iso="2027-01-16",slot_window="afternoon")
    payload = thread([("customer",text) for text in texts])
    payload["now"] = now + "T10:00:00+05:30"
    for message in payload["messages"]: message["ts"] = payload["now"]
    before = sum(slot["booked"] for slot in mock_appmod.SLOTS.values())
    with TestClient(app) as client:
        app.state.pipeline._extractor = Extractor()
        response = client.post("/process",json=payload)
        assert response.status_code == 200
        assert (response.json()["booking"]["status"] == "booked") == allowed
    assert len(mock_appmod.TICKETS) == 1
    assert sum(slot["booked"] for slot in mock_appmod.SLOTS.values()) - before == int(allowed)
