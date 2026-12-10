/** Payload sent to the backend for Tally test/save. Holds no secrets. */
export interface TallyConfigPayload {
  host: string;
  port: number;
  /** Expected company name; blank = accept the single loaded company. */
  company: string;
  timeout_seconds: number;
}

/** Config returned by the backend. */
export interface TallyConfigResponse {
  configured: boolean;
  host: string;
  port: number;
  company: string;
  timeout_seconds: number;
  configured_at: string | null;
}

export interface TallyTestResponse {
  ok: boolean;
  message: string;
  companies: string[];
  active_company: string | null;
  latency_ms: number | null;
}
