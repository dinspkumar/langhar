export type FirestoreMode = 'emulator' | 'cloud' | 'unconfigured';
export type EditableFirestoreMode = 'emulator' | 'cloud';
export type CredentialsSource = 'emulator' | 'service_account' | 'adc' | 'none';
export type DbConfigSource = 'saved' | 'env' | 'none';

/** Firestore status derived from saved settings or backend environment variables / ADC. */
export interface DbConfigResponse {
  configured: boolean;
  mode: FirestoreMode;
  project_id: string;
  database_id: string;
  emulator_host: string | null;
  credentials_source: CredentialsSource;
}

export interface DbConfigDetailsResponse extends DbConfigResponse {
  credentials_path: string | null;
  source: DbConfigSource;
}

export interface DbConfigPayload {
  mode: EditableFirestoreMode;
  project_id: string;
  database_id: string;
  emulator_host: string | null;
  credentials_path: string | null;
}

export interface DbCredentialsUploadResponse {
  credentials_path: string;
  project_id: string;
}

export interface DbTestResponse {
  ok: boolean;
  message: string;
  mode: FirestoreMode;
  project_id: string;
  database_id: string;
  latency_ms: number | null;
}
