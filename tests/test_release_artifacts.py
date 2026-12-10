from scripts.export_release_logs import sanitize, user_visible_record


def test_transcript_export_redacts_credentials_without_fabricating_events():
    original = {"role":"user","prompt_tokens":12,"authorization":"Bearer private",
        "content":[{"text":"LLM_API_KEY='configured-secret-value' X-Revora-Advisor-Token: 1234567890secret"}]}
    result = sanitize(original,["configured-secret-value"])
    assert result["role"] == "user" and result["prompt_tokens"] == 12
    assert result["authorization"] == "[REDACTED]"
    assert "configured-secret-value" not in str(result)
    assert "1234567890secret" not in str(result)


def test_export_keeps_visible_history_and_omits_internal_only_events():
    assert user_visible_record({"type":"response_item","payload":{"type":"message","role":"user"}})
    assert user_visible_record({"type":"response_item","payload":{"type":"custom_tool_call_output"}})
    assert not user_visible_record({"type":"response_item","payload":{"type":"reasoning"}})
    assert not user_visible_record({"type":"response_item","payload":{"type":"message","role":"developer"}})
    assert not user_visible_record({"type":"turn_context","payload":{}})
