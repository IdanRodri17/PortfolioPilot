/**
 * Shared Hebrew labels for values the backend sends as English enums (V41).
 * The UI is Hebrew-only; report prose follows Settings → report language.
 */
import type { RiskProfile } from "@/lib/types";

export const RISK_LABEL: Record<RiskProfile, string> = {
  conservative: "שמרני",
  balanced: "מאוזן",
  aggressive: "אגרסיבי",
};

// Index 0 = Monday, matching the backend weekday ints.
export const WEEKDAYS_HE = ["יום שני", "יום שלישי", "יום רביעי", "יום חמישי", "יום שישי", "שבת", "יום ראשון"];

export const SENTIMENT_LABEL: Record<string, string> = {
  Positive: "חיובי",
  Neutral: "ניטרלי",
  Negative: "שלילי",
};

export const ACTION_LABEL: Record<string, string> = {
  reduce: "הקטנה",
  increase: "הגדלה",
  hold: "החזקה",
};

export const CONCENTRATION_LABEL: Record<string, string> = {
  low: "נמוך",
  moderate: "בינוני",
  medium: "בינוני",
  high: "גבוה",
};
