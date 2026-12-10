import type { AvailabilitySlot, CockpitThreadSnapshot, EvidenceItem } from "../types/cockpit";

export function formatDemoTimestamp(iso: string): string {
  if (!iso) return "";
  try {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return iso;
    return dt.toLocaleString("en-IN", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
      timeZone: "Asia/Kolkata",
    });
  } catch {
    return iso;
  }
}

export function formatSlotDate(isoDate?: string | null): string {
  if (!isoDate) return "Unresolved";
  try {
    const [y, m, d] = isoDate.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    return dt.toLocaleDateString("en-IN", {
      weekday: "short",
      day: "numeric",
      month: "short",
      timeZone: "UTC",
    });
  } catch {
    return isoDate;
  }
}

export function intentLabel(intent: string): string {
  const map: Record<string, string> = {
    service_booking: "Service Booking",
    reschedule: "Reschedule Slot",
    cancel: "Cancel Appointment",
    pickup_drop: "Pickup & Drop",
    complaint: "Customer Complaint",
    insurance_renewal: "Insurance Renewal",
    payment_query: "Payment Inquiry",
    status_query: "Status Inquiry",
    other: "General / Unclassified",
  };
  return map[intent] ?? intent;
}

export function issueLabel(issue: string): string {
  const map: Record<string, string> = {
    periodic_service: "Periodic Service",
    brakes: "Brakes",
    ac: "AC / Cooling",
    engine: "Engine",
    electrical: "Electrical",
    battery: "Battery",
    tyres: "Tyres",
    body_paint: "Body & Paint",
    noise_vibration: "Noise & Vibration",
    other: "Other Vehicle Issue",
    none: "No Mechanical Issue",
  };
  return map[issue] ?? issue;
}

export function escalationReasonLabel(reason: string): string {
  const map: Record<string, string> = {
    legal_threat: "Legal / Consumer Court Threat",
    safety_risk: "Vehicle Safety Risk",
    angry: "Severe Anger / Review Threat",
    none: "None",
  };
  return map[reason] ?? reason;
}

export function salesInterestLabel(interest: string): string {
  const map: Record<string, string> = {
    new_car: "New Car Inquiry",
    exchange: "Vehicle Exchange",
    accessories: "Accessories Purchase",
    extended_warranty: "Extended Warranty",
    none: "None",
  };
  return map[interest] ?? interest;
}

export function windowLabel(win?: string | null): string {
  if (!win) return "";
  return win.charAt(0).toUpperCase() + win.slice(1);
}

export function buildRecoveryReplyDraft(params: {
  lang: "en" | "hinglish" | "hi";
  customerName?: string | null;
  vehicleModel?: string | null;
  selectedSlot?: AvailabilitySlot | null;
  snapshot: CockpitThreadSnapshot;
}): string {
  const { lang, customerName, vehicleModel, selectedSlot, snapshot } = params;
  const name = customerName?.split(" ")[0] || (lang === "en" ? "there" : "ji");
  const car = vehicleModel || (lang === "hi" ? "आपकी गाड़ी" : "your vehicle");
  const reqDate = snapshot.booking_outcome.requested_date
    ? formatSlotDate(snapshot.booking_outcome.requested_date)
    : null;
  const reqWin = windowLabel(snapshot.booking_outcome.requested_window);

  if (!selectedSlot) {
    if (lang === "hi") {
      return `नमस्ते ${name}, शर्मा मोटर्स सर्विस से बोल रहे हैं। ${car} की बुकिंग के लिए कृपया अपनी पसंदीदा तारीख और समय (सुबह / दोपहर / शाम) कन्फर्म करें ताकि हम स्लॉट बुक कर सकें।`;
    }
    if (lang === "hinglish") {
      return `Namaste ${name}, Sharma Motors Service se message hai. ${car} ki service ke liye please preferred date aur morning/afternoon/evening window confirm kar dijiye.`;
    }
    return `Hello ${name}, this is Sharma Motors Service. For ${car}, could you please confirm your preferred date and window (morning, afternoon, or evening) so we can book your slot?`;
  }

  const altDate = formatSlotDate(selectedSlot.date);
  const altWin = windowLabel(selectedSlot.window);
  const winHi: Record<string, string> = {
    morning: "सुबह",
    afternoon: "दोपहर",
    evening: "शाम",
  };
  const altWinHi = winHi[selectedSlot.window] ?? altWin;

  if (lang === "hi") {
    const unavailablePart = reqDate
      ? `${reqDate} ${winHi[snapshot.booking_outcome.requested_window ?? ""] ?? ""} का स्लॉट उपलब्ध नहीं है। `
      : "";
    return `नमस्ते ${name}, शर्मा मोटर्स सर्विस। ${unavailablePart}${car} के लिए ${altDate} (${altWinHi}) को स्लॉट खाली है। क्या हम यह समय कन्फर्म कर दें?`;
  }
  if (lang === "hinglish") {
    const unavailablePart = reqDate ? `${reqDate} ${reqWin} slot available nahi hai. ` : "";
    return `Namaste ${name}, Sharma Motors Service. ${unavailablePart}${car} ke liye ${altDate} (${altWin}) open hai. Kya hum ye slot confirm kar dein?`;
  }
  const unavailablePart = reqDate ? `${reqDate} (${reqWin}) is currently unavailable. ` : "";
  return `Hello ${name}, Sharma Motors Service here. ${unavailablePart}We have an open bay for ${car} on ${altDate} (${altWin}). Would you like us to confirm this slot?`;
}

export interface TextSegment {
  text: string;
  highlighted: boolean;
  contradicting: boolean;
}

/** Split message text safely around the target EvidenceItem span. Handles unicode & missing offsets gracefully. */
export function segmentTextWithEvidence(
  text: string,
  msgId: string,
  activeEvidence: EvidenceItem | null,
): TextSegment[] {
  if (!activeEvidence || activeEvidence.msg_id !== msgId) {
    return [{ text, highlighted: false, contradicting: false }];
  }

  const isContra = activeEvidence.stance === "contradicting" || activeEvidence.superseded;
  const codePoints = Array.from(text);
  let start = -1;
  let end = -1;

  if (
    typeof activeEvidence.char_start === "number" &&
    typeof activeEvidence.char_end === "number" &&
    activeEvidence.char_start >= 0 &&
    activeEvidence.char_end > activeEvidence.char_start &&
    activeEvidence.char_end <= codePoints.length
  ) {
    const sliced = codePoints.slice(activeEvidence.char_start, activeEvidence.char_end).join("");
    if (!activeEvidence.exact_quote || sliced === activeEvidence.exact_quote) {
      start = activeEvidence.char_start;
      end = activeEvidence.char_end;
    }
  }

  if (start === -1 && activeEvidence.exact_quote) {
    const utf16Idx = text.indexOf(activeEvidence.exact_quote);
    if (utf16Idx !== -1) {
      start = Array.from(text.slice(0, utf16Idx)).length;
      end = start + Array.from(activeEvidence.exact_quote).length;
    }
  }

  if (start === -1 || end <= start) {
    return [{ text, highlighted: false, contradicting: false }];
  }

  const parts: TextSegment[] = [];
  if (start > 0) parts.push({ text: codePoints.slice(0, start).join(""), highlighted: false, contradicting: false });
  parts.push({ text: codePoints.slice(start, end).join(""), highlighted: true, contradicting: isContra });
  if (end < codePoints.length) parts.push({ text: codePoints.slice(end).join(""), highlighted: false, contradicting: false });
  return parts;
}
