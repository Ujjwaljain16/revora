import type {
  AvailabilityResponse,
  CockpitInboxResponse,
  CockpitMeta,
  CockpitThreadRecord,
  HandoverStatus,
  QueueKey,
  SalesFollowUpStatus,
  SimulatorPayload,
} from "../types/cockpit";

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const errBody = (await resp.json()) as { detail?: string };
      if (errBody?.detail) detail = errBody.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const cockpitClient = {
  getMeta(): Promise<CockpitMeta> {
    return apiFetch<CockpitMeta>("/api/cockpit/meta");
  },

  getInbox(queue: QueueKey, query: string): Promise<CockpitInboxResponse> {
    const params = new URLSearchParams({ queue });
    if (query.trim()) params.set("q", query.trim());
    return apiFetch<CockpitInboxResponse>(`/api/cockpit/inbox?${params.toString()}`);
  },

  getThread(threadId: string): Promise<CockpitThreadRecord> {
    return apiFetch<CockpitThreadRecord>(`/api/cockpit/threads/${encodeURIComponent(threadId)}`);
  },

  updateHandover(
    threadId: string,
    body: { status: HandoverStatus; assigned_to?: string; note?: string },
  ): Promise<CockpitThreadRecord> {
    return apiFetch<CockpitThreadRecord>(
      `/api/cockpit/threads/${encodeURIComponent(threadId)}/handover`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  updateSales(
    threadId: string,
    body: { status: SalesFollowUpStatus; note?: string },
  ): Promise<CockpitThreadRecord> {
    return apiFetch<CockpitThreadRecord>(
      `/api/cockpit/threads/${encodeURIComponent(threadId)}/sales`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  addNote(threadId: string, text: string): Promise<CockpitThreadRecord> {
    return apiFetch<CockpitThreadRecord>(
      `/api/cockpit/threads/${encodeURIComponent(threadId)}/notes`,
      { method: "POST", body: JSON.stringify({ text }) },
    );
  },

  getAvailability(anchorDate: string): Promise<AvailabilityResponse> {
    const params = new URLSearchParams({ anchor_date: anchorDate });
    return apiFetch<AvailabilityResponse>(`/api/cockpit/availability?${params.toString()}`);
  },

  simulateThread(payload: SimulatorPayload): Promise<CockpitThreadRecord> {
    return apiFetch<CockpitThreadRecord>("/api/cockpit/simulate", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  resetDemo(): Promise<{ seeded_count: number }> {
    return apiFetch<{ seeded_count: number }>("/api/cockpit/reset-demo", {
      method: "POST",
    });
  },
};
