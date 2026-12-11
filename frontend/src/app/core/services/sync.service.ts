import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ClearDataResult, SyncRun, SyncRunPayload } from '../models/sync.model';

@Injectable({ providedIn: 'root' })
export class SyncService {
  private readonly http = inject(HttpClient);

  /** Starts a sync run; resolves with the run as created (status 202). */
  start(payload: SyncRunPayload): Observable<SyncRun> {
    return this.http.post<SyncRun>('/api/sync/runs', payload);
  }

  cancel(runId: number): Observable<SyncRun> {
    return this.http.post<SyncRun>(`/api/sync/runs/${runId}/cancel`, {});
  }

  clearSyncedData(): Observable<ClearDataResult> {
    return this.http.delete<ClearDataResult>('/api/tally/data');
  }

  list(limit = 50): Observable<SyncRun[]> {
    return this.http.get<SyncRun[]>('/api/sync/runs', { params: { limit } });
  }

  get(runId: number): Observable<SyncRun> {
    return this.http.get<SyncRun>(`/api/sync/runs/${runId}`);
  }
}
