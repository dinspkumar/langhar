export type FirestoreMode = 'emulator' | 'cloud' | 'unconfigured';
export type CredentialsSource = 'emulator' | 'service_account' | 'adc' | 'none';

/** Read-only Firestore status derived from backend environment variables / ADC. */
export interface DbConfigResponse {
  configured: boolean;
  mode: FirestoreMode;
  project_id: string;
  database_id: string;
  emulator_host: string | null;
  credentials_source: CredentialsSource;
}

export interface DbTestResponse {
  ok: boolean;
  message: string;
  mode: FirestoreMode;
  project_id: string;
  database_id: string;
  latency_ms: number | null;
}
