"""Export authentic workspace transcripts with redactions and provenance; no invented summaries."""
import hashlib
import json
from pathlib import Path
import re
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
AI_LOGS_DIR = ROOT / "ai-logs"
TRANSCRIPT = Path.home() / ".gemini/antigravity/brain/f2e8ec17-0b04-431a-9544-11d52626f100/.system_generated/logs/transcript.jsonl"
CODEX_SESSIONS = Path.home() / ".codex/sessions"
SECRET_KEY = re.compile(r"api[_-]?key|password|authorization|(?:auth|reviewer|process|access|refresh).*token|^token$|^secret$", re.I)


def known_secrets():
    result = []
    if (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                value = value.strip().strip("\"'")
                if SECRET_KEY.search(key) and len(value) >= 8: result.append(value)
    return result


def sanitize_text(text, secrets):
    for value in secrets: text = text.replace(value, "[REDACTED_CONFIGURED_SECRET]")
    for pattern in [r"AIza[0-9A-Za-z_-]{20,}", r"gsk_[0-9A-Za-z_-]{20,}",
                    r"sk-or-[0-9A-Za-z_-]{20,}", r"gh[pousr]_[0-9A-Za-z]{20,}"]:
        text = re.sub(pattern, "[REDACTED_CREDENTIAL]", text)
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._-]{12,}", r"\1[REDACTED]", text)
    text = re.sub(r'''(?i)((?:LLM_API_KEY|PROCESS_AUTH_TOKEN|ADVISOR_AUTH_TOKEN|REVIEWER_DEMO_TOKEN|X-Revora-(?:Eval|Advisor|Reviewer)-Token)["']?\s*[:=]\s*["']?)([^\s"',}\]]+)''', r"\1[REDACTED]", text)
    text = re.sub(r"(?i)C:[\\/]+Users[\\/]+[^\\/\s\"]+", r"C:/Users/<USER>", text)
    return text


def sanitize(obj, secrets):
    if isinstance(obj, str): return sanitize_text(obj, secrets)
    if isinstance(obj, list): return [sanitize(x, secrets) for x in obj]
    if isinstance(obj, dict):
        return {k: "[REDACTED]" if SECRET_KEY.search(k) else sanitize(v, secrets) for k,v in obj.items()}
    return obj


def user_visible_record(item):
    kind = item.get("type", "")
    if kind in {"USER_INPUT", "GENERIC", "PLANNER_RESPONSE", "ERROR_MESSAGE"}:
        return True  # original Antigravity user/model/tool records
    payload = item.get("payload", {})
    if not isinstance(payload,dict): return False
    if kind == "response_item":
        if payload.get("role") in {"system","developer"} or payload.get("channel") == "analysis": return False
        return payload.get("type") in {"message","function_call","function_call_output","custom_tool_call","custom_tool_call_output"}
    return kind == "event_msg" and payload.get("type") in {"user_message","agent_message"}


def export_logs():
    AI_LOGS_DIR.mkdir(exist_ok=True)
    sources = []
    if TRANSCRIPT.exists(): sources.append(("antigravity", TRANSCRIPT))
    for path in sorted(CODEX_SESSIONS.rglob("*.jsonl")):
        try:
            with path.open(encoding="utf-8") as handle: metadata = json.loads(handle.readline())
            cwd = str(metadata.get("payload", {}).get("cwd", "")).replace("\\", "/").lower()
            if cwd == ROOT.as_posix().lower(): sources.append(("codex", path))
        except (OSError, ValueError): continue
    if not sources: raise FileNotFoundError("No authentic Revora transcript sources accessible")
    secrets = known_secrets()
    receipts = []
    for index, (kind, source) in enumerate(sources):
        raw = source.read_bytes()
        lines, skipped, internal = [], 0, 0
        for line in raw.decode("utf-8", errors="replace").splitlines():
            if not line.strip(): continue
            try: item = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1; continue
            if not user_visible_record(item):
                internal += 1; continue
            lines.append(json.dumps(sanitize(item, secrets), ensure_ascii=False))
        output = AI_LOGS_DIR / ("antigravity_session_sanitized.jsonl" if kind == "antigravity" else f"codex_session_{index:02d}_sanitized.jsonl")
        output.write_text("\n".join(lines) + "\n", encoding="utf-8")
        receipts.append({"source_kind":kind, "source_basename":source.name,
            "source_sha256":hashlib.sha256(raw).hexdigest(), "source_bytes_at_export":len(raw),
            "export":output.name,"export_sha256":hashlib.sha256(output.read_bytes()).hexdigest(),
            "records":len(lines),"incomplete_or_invalid_records_not_exported":skipped,"internal_only_records_omitted":internal})
    manifest = {"exported_at_utc":datetime.now(timezone.utc).isoformat(), "sources":receipts,
        "transformation":"Preserve original user-visible messages/tool records in order; redact secrets and local user paths; omit internal-only prompts/telemetry; no invented turns or retrospective summaries.",
        "limitations":"Current session remains active. The final reply and later tool events require a fresh export after this turn. Metadata selection includes only Codex sessions whose recorded cwd is this workspace."}
    (AI_LOGS_DIR / "manifest.json").write_text(json.dumps(manifest,indent=2), encoding="utf-8")
    (AI_LOGS_DIR / "README.md").write_text(
        "# Genuine sanitized AI development logs\n\n"
        "These JSONL files are exports of accessible Antigravity and Codex workspace transcripts. "
        "User-visible records retain their order and structure; credentials and local account paths are redacted, and internal-only prompts/telemetry are omitted. "
        "No conversation turns or milestone claims were synthesized.\n\n"
        "[manifest.json](manifest.json) records source/export hashes, record counts, export time and skipped incomplete records. "
        "The active session's final reply is not yet present; rerun `python -m scripts.export_release_logs` after the turn for a complete trailing export. "
        "The source files stay outside the repository and are never modified.\n", encoding="utf-8")
    print(json.dumps({"sources":len(receipts),"records":sum(r['records'] for r in receipts),"exported":True}))
    return manifest


if __name__ == "__main__": export_logs()
