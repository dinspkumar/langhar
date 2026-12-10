import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, finalize, of, shareReplay, tap } from 'rxjs';
import { DbConfigResponse, DbTestResponse } from '../models/db-config.model';

@Injectable({ providedIn: 'root' })
export class DbConfigService {
  private readonly http = inject(HttpClient);

  /** Last Firestore config loaded from the backend; null until first load settles. */
  readonly config = signal<DbConfigResponse | null>(null);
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

  testConnection(): Observable<DbTestResponse> {
    return this.http.post<DbTestResponse>('/api/config/db/test', {});
  }
}
