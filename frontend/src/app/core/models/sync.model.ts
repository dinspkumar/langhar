export type SyncRunStatus = 'running' | 'succeeded' | 'partial' | 'failed' | 'cancelled';
export type SyncStepStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped';

export interface SyncStep {
  name: string;
  status: SyncStepStatus;
  count: number;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface SyncRun {
  id: number;
  status: SyncRunStatus;
  company_name: string;
  tally_host: string;
  tally_port: number;
  from_date: string;
  to_date: string;
  steps: SyncStep[];
  counts: Record<string, number>;
  error: string;
  started_at: string | null;
  finished_at: string | null;
}

/** Optional ISO date window (yyyy-mm-dd); omit both for the current FY. */
export interface SyncRunPayload {
  from_date: string | null;
  to_date: string | null;
  all_history?: boolean;
}

export interface ClearFirestoreResult {
  cleared: boolean;
  deleted_total: number;
  collections: Record<string, number>;
}
