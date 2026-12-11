import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subscription } from 'rxjs';
import { LogEntry, LogsResponse, LogsService } from '../../core/services/logs.service';
import { extractApiErrorMessage } from '../../core/utils/api-error';

type LevelFilter = '' | 'WARNING' | 'ERROR';

@Component({
  selector: 'app-logs-tab',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../styles/settings.css',
  template: `
    <div class="settings-stack">
      <section class="panel settings-panel" aria-labelledby="logs-panel-title">
        <header class="settings-panel-header">
          <div class="settings-section-icon" aria-hidden="true">
            <span class="material-symbols-outlined">terminal</span>
          </div>
          <div class="settings-panel-heading">
            <p class="settings-section-kicker">Diagnostics</p>
            <h2 class="panel-title" id="logs-panel-title">Application logs</h2>
            <p class="panel-subtitle">
              Inspect backend errors, warnings, and sync activity from
              <span class="mono">{{ logData()?.path || 'langhar.log' }}</span>.
            </p>
          </div>
          @if (logData(); as data) {
            <span class="saved-pill saved-pill-neutral">
              {{ data.exists ? formatBytes(data.size_bytes) + ' · ' + data.total_lines + ' lines' : 'No log file yet' }}
            </span>
          }
        </header>

        <div class="panel-content logs-body">
          <div class="logs-toolbar">
            <div class="logs-filters">
              <label class="logs-control">
                <span class="logs-control-label">Level</span>
                <select
                  aria-label="Filter by log level"
                  [value]="levelFilter()"
                  (change)="onLevelChange($any($event.target).value)"
                >
                  <option value="">All levels</option>
                  <option value="WARNING">Warnings &amp; errors</option>
                  <option value="ERROR">Errors only</option>
                </select>
              </label>

              <label class="logs-control">
                <span class="logs-control-label">Show</span>
                <select
                  aria-label="Maximum entries to show"
                  [value]="lineLimit()"
                  (change)="onLimitChange($any($event.target).value)"
                >
                  <option value="100">Last 100</option>
                  <option value="200">Last 200</option>
                  <option value="500">Last 500</option>
                  <option value="1000">Last 1000</option>
                </select>
              </label>

              <form class="logs-search-form" (submit)="onSearchSubmit($event)">
                <input
                  type="search"
                  aria-label="Search log messages"
                  placeholder="Filter by message or module…"
                  [value]="searchQuery()"
                  (input)="searchQuery.set($any($event.target).value)"
                />
                <button type="submit" class="button-quiet button-small">Filter</button>
              </form>
            </div>

            <div class="logs-actions">
              <button
                type="button"
                class="button-quiet button-small"
                [disabled]="loading()"
                (click)="loadLogs()"
              >
                <span class="material-symbols-outlined" aria-hidden="true">refresh</span>
                Refresh
              </button>
              <button
                type="button"
                class="button-quiet button-small"
                [disabled]="!logData()?.exists || downloading()"
                (click)="download()"
              >
                <span class="material-symbols-outlined" aria-hidden="true">download</span>
                Download
              </button>
              <button
                type="button"
                class="button-quiet button-small"
                [disabled]="!logData()?.exists || clearing()"
                (click)="clear()"
              >
                <span class="material-symbols-outlined" aria-hidden="true">delete_sweep</span>
                Clear
              </button>
            </div>
          </div>

          @if (errorMessage(); as error) {
            <div class="alert-banner alert-error" role="alert">
              <span class="material-symbols-outlined" aria-hidden="true">error</span>
              <div class="alert-content">{{ error }}</div>
              <button type="button" (click)="loadLogs()">Try again</button>
            </div>
          }

          @if (loading() && !logData()) {
            <div class="logs-empty" role="status" aria-live="polite">
              Loading application logs…
            </div>
          } @else if (displayedEntries().length === 0) {
            <div class="logs-empty">
              @if (!logData()?.exists) {
                No log file has been created yet. Logs appear here once the backend writes events.
              } @else {
                No log entries match the current filter.
              }
            </div>
          } @else {
            <div class="logs-list" role="log" aria-label="Application log entries">
              @for (entry of displayedEntries(); track entry.line_number) {
                <article class="log-entry" [class]="'log-entry log-level-' + entry.level.toLowerCase()">
                  <header class="log-entry-meta">
                    <span class="log-badge" [class]="'log-badge log-badge-' + entry.level.toLowerCase()">
                      {{ entry.level }}
                    </span>
                    @if (entry.timestamp) {
                      <time class="mono log-time">{{ entry.timestamp }}</time>
                    }
                    @if (entry.logger) {
                      <span class="mono log-logger">{{ entry.logger }}</span>
                    }
                    <span class="mono log-line-num">L{{ entry.line_number }}</span>
                  </header>
                  <pre class="mono log-message">{{ entry.message }}</pre>
                </article>
              }
            </div>
          }
        </div>
      </section>
    </div>
  `,
  styles: `
    .logs-body {
      display: grid;
      gap: 14px;
    }

    .logs-toolbar {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      justify-content: space-between;
      gap: 12px;
    }

    .logs-filters {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      gap: 10px;
    }

    .logs-control {
      display: grid;
      gap: 4px;
    }

    .logs-control-label {
      color: var(--muted);
      font-size: 0.68rem;
      font-weight: 650;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }

    .logs-control select,
    .logs-search-form input {
      min-height: 34px;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 0 10px;
      background: var(--surface);
      color: var(--text-strong);
      font-size: 0.78rem;
    }

    .logs-search-form {
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .logs-search-form input {
      width: min(260px, 60vw);
    }

    .logs-actions {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }

    .logs-empty {
      border: 1px dashed var(--line);
      border-radius: 10px;
      padding: 28px 18px;
      text-align: center;
      color: var(--muted);
      font-size: 0.8rem;
    }

    .logs-list {
      display: grid;
      gap: 8px;
      max-height: 60vh;
      overflow-y: auto;
      padding-right: 4px;
    }

    .log-entry {
      border: 1px solid var(--line-soft);
      border-left: 3px solid var(--line);
      border-radius: 8px;
      padding: 9px 12px;
      background: #fcfbf8;
    }

    .log-entry.log-level-error,
    .log-entry.log-level-critical {
      border-left-color: #c53b2b;
      background: #fdf6f5;
    }

    .log-entry.log-level-warning {
      border-left-color: #b7791f;
      background: #fdfaf2;
    }

    .log-entry-meta {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      margin-bottom: 5px;
      font-size: 0.7rem;
    }

    .log-badge {
      border-radius: 999px;
      padding: 1px 7px;
      font-size: 0.62rem;
      font-weight: 700;
      letter-spacing: 0.05em;
      background: #ece9e0;
      color: #4f4b40;
    }

    .log-badge-error,
    .log-badge-critical {
      background: #fbe3df;
      color: #9e271a;
    }

    .log-badge-warning {
      background: #faeccd;
      color: #8a560e;
    }

    .log-time,
    .log-logger,
    .log-line-num {
      color: var(--muted);
    }

    .log-line-num {
      margin-left: auto;
    }

    .log-message {
      margin: 0;
      color: var(--text-strong);
      font-size: 0.74rem;
      line-height: 1.45;
      white-space: pre-wrap;
      word-break: break-word;
    }
  `,
})
export class LogsTab {
  private readonly logsService = inject(LogsService);
  private readonly destroyRef = inject(DestroyRef);

  readonly loading = signal(false);
  readonly downloading = signal(false);
  readonly clearing = signal(false);
  readonly errorMessage = signal<string | null>(null);
  readonly logData = signal<LogsResponse | null>(null);

  readonly levelFilter = signal<LevelFilter>('');
  readonly lineLimit = signal(200);
  readonly searchQuery = signal('');

  /** Newest entries first so recent errors appear at the top. */
  readonly displayedEntries = computed<readonly LogEntry[]>(() => {
    const entries = this.logData()?.entries ?? [];
    return [...entries].reverse();
  });

  private activeSub: Subscription | null = null;

  constructor() {
    this.loadLogs();
  }

  loadLogs(): void {
    this.activeSub?.unsubscribe();
    this.loading.set(true);
    this.errorMessage.set(null);

    this.activeSub = this.logsService
      .getLogs({
        lines: this.lineLimit(),
        level: this.levelFilter() || undefined,
        q: this.searchQuery(),
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (response) => {
          this.logData.set(response);
          this.loading.set(false);
        },
        error: (err: HttpErrorResponse) => {
          this.errorMessage.set(extractApiErrorMessage(err, 'Could not load application logs.'));
          this.loading.set(false);
        },
      });
  }

  onLevelChange(value: string): void {
    this.levelFilter.set((value as LevelFilter) || '');
    this.loadLogs();
  }

  onLimitChange(value: string): void {
    const parsed = Number.parseInt(value, 10);
    if (!Number.isNaN(parsed) && parsed > 0) {
      this.lineLimit.set(parsed);
      this.loadLogs();
    }
  }

  onSearchSubmit(event: Event): void {
    event.preventDefault();
    this.loadLogs();
  }

  download(): void {
    this.downloading.set(true);
    this.errorMessage.set(null);
    this.logsService
      .downloadLogs()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (response) => {
          const blob = response.body;
          if (blob) {
            const url = URL.createObjectURL(blob);
            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.download = 'langhar.log';
            anchor.click();
            URL.revokeObjectURL(url);
          }
          this.downloading.set(false);
        },
        error: (err: HttpErrorResponse) => {
          this.errorMessage.set(extractApiErrorMessage(err, 'Could not download log file.'));
          this.downloading.set(false);
        },
      });
  }

  clear(): void {
    if (!window.confirm('Clear all entries in langhar.log?')) return;
    this.clearing.set(true);
    this.errorMessage.set(null);
    this.logsService
      .clearLogs()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.clearing.set(false);
          this.loadLogs();
        },
        error: (err: HttpErrorResponse) => {
          this.errorMessage.set(extractApiErrorMessage(err, 'Could not clear log file.'));
          this.clearing.set(false);
        },
      });
  }

  formatBytes(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }
}
