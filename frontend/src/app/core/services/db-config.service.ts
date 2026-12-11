import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, finalize, of, shareReplay, tap } from 'rxjs';
import {
  DbConfigDetailsResponse,
  DbConfigPayload,
  DbConfigResponse,
  DbCredentialsUploadResponse,
  DbTestResponse,
} from '../models/db-config.model';

@Injectable({ providedIn: 'root' })
export class DbConfigService {
  private readonly http = inject(HttpClient);

  /** Last Firestore config loaded from the backend; null until first load settles. */
  readonly config = signal<DbConfigResponse | null>(null);
  readonly details = signal<DbConfigDetailsResponse | null>(null);
  readonly isConfigured = computed(() => this.config()?.configured ?? false);

  private inflightLoad$: Observable<DbConfigResponse> | null = null;

  /** Returns the cached config if already loaded, otherwise shares one GET. */
  ensureLoaded(): Observable<DbConfigResponse> {
    const cached = this.config();
    if (cached !== null) return of(cached);
    return this.load();
  }

  load(): Observable<DbConfigResponse> {
    if (this.inflightLoad$) return this.inflightLoad$;
    this.inflightLoad$ = this.http.get<DbConfigResponse>('/api/config/db').pipe(
      tap((config) => this.config.set(config)),
      finalize(() => {
        this.inflightLoad$ = null;
      }),
      shareReplay(1),
    );
    return this.inflightLoad$;
  }

  loadDetails(): Observable<DbConfigDetailsResponse> {
    return this.http.get<DbConfigDetailsResponse>('/api/config/db/details').pipe(
      tap((details) => {
        this.details.set(details);
        this.config.set(details);
      }),
    );
  }

  save(payload: DbConfigPayload): Observable<DbConfigDetailsResponse> {
    return this.http.put<DbConfigDetailsResponse>('/api/config/db', payload).pipe(
      tap((details) => {
        this.details.set(details);
        this.config.set(details);
      }),
    );
  }

  reset(): Observable<void> {
    return this.http.delete<void>('/api/config/db').pipe(
      tap(() => {
        this.details.set(null);
        this.config.set(null);
      }),
    );
  }

  uploadCredentials(content: string): Observable<DbCredentialsUploadResponse> {
    return this.http.post<DbCredentialsUploadResponse>('/api/config/db/credentials', { content });
  }

  testConnection(payload?: DbConfigPayload): Observable<DbTestResponse> {
    return this.http.post<DbTestResponse>('/api/config/db/test', payload ?? {});
  }
}
