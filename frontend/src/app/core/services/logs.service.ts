import { HttpClient, HttpParams, HttpResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export interface LogEntry {
  line_number: number;
  timestamp: string | null;
  level: string;
  logger: string | null;
  message: string;
}

export interface LogsResponse {
  path: string;
  exists: boolean;
  size_bytes: number;
  total_lines: number;
  entries: LogEntry[];
}

export interface LogsQuery {
  lines?: number;
  level?: string;
  q?: string;
}

@Injectable({ providedIn: 'root' })
export class LogsService {
  private readonly http = inject(HttpClient);

  getLogs(query: LogsQuery = {}): Observable<LogsResponse> {
    let params = new HttpParams();
    if (query.lines !== undefined) {
      params = params.set('lines', String(query.lines));
    }
    if (query.level) {
      params = params.set('level', query.level);
    }
    if (query.q?.trim()) {
      params = params.set('q', query.q.trim());
    }
    return this.http.get<LogsResponse>('/api/logs', { params });
  }

  downloadLogs(): Observable<HttpResponse<Blob>> {
    return this.http.get('/api/logs/download', {
      observe: 'response',
      responseType: 'blob',
    });
  }

  clearLogs(): Observable<{ cleared: boolean }> {
    return this.http.delete<{ cleared: boolean }>('/api/logs');
  }
}
