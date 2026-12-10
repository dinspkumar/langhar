import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, finalize, of, shareReplay, tap } from 'rxjs';
import {
  TallyConfigPayload,
  TallyConfigResponse,
  TallyTestResponse,
} from '../models/tally-config.model';

@Injectable({ providedIn: 'root' })
export class TallyConfigService {
  private readonly http = inject(HttpClient);

  /** Last Tally config loaded from the backend; null until first load settles. */
  readonly config = signal<TallyConfigResponse | null>(null);
  readonly isConfigured = computed(() => this.config()?.configured ?? false);

  private inflightLoad$: Observable<TallyConfigResponse> | null = null;

  /** Returns the cached config if already loaded, otherwise shares one GET. */
  ensureLoaded(): Observable<TallyConfigResponse> {
    const cached = this.config();
    if (cached !== null) return of(cached);
    return this.load();
  }

  load(): Observable<TallyConfigResponse> {
    if (this.inflightLoad$) return this.inflightLoad$;
    this.inflightLoad$ = this.http.get<TallyConfigResponse>('/api/config/tally').pipe(
      tap((config) => this.config.set(config)),
      finalize(() => {
        this.inflightLoad$ = null;
      }),
      shareReplay(1),
    );
    return this.inflightLoad$;
  }

  testConnection(payload: TallyConfigPayload): Observable<TallyTestResponse> {
    return this.http.post<TallyTestResponse>('/api/config/tally/test', payload);
  }

  save(payload: TallyConfigPayload): Observable<TallyConfigResponse> {
    return this.http.post<TallyConfigResponse>('/api/config/tally', payload).pipe(
      tap((config) => this.config.set(config)),
    );
  }

  remove(): Observable<void> {
    return this.http.delete<void>('/api/config/tally').pipe(
      tap(() => this.config.set(null)),
    );
  }
}
