import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Subscription } from 'rxjs';
import { SyncRun } from '../../core/models/sync.model';
import { SyncService } from '../../core/services/sync.service';
import { formatDateTime, statusLabel } from '../../core/utils/sync-format';
import { PageGate } from '../../shared/components/page-gate/page-gate';
import { SyncSteps } from '../../shared/components/sync-steps/sync-steps';

@Component({
  selector: 'app-sync-history-panel',
  standalone: true,
  imports: [PageGate, SyncSteps],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="history-stack">
      @if (loading()) {
        <section class="panel" aria-label="Loading sync history">
          <div class="panel-content history-loading" role="status" aria-live="polite" aria-busy="true">
            <span class="spinner" aria-hidden="true"></span> Loading sync history…
          </div>
        </section>
      } @else if (loadError(); as error) {
        <div class="alert-banner alert-error" role="alert">
          <span class="material-symbols-outlined" aria-hidden="true">error</span>
          <div class="alert-content">{{ error }}</div>
          <button type="button" (click)="loadRuns()">
            <span class="material-symbols-outlined" aria-hidden="true">refresh</span> Try again
          </button>
        </div>
      } @else if (runs().length === 0) {
        <app-page-gate
          mode="empty"
          kicker="Sync history"
          title="No sync runs yet"
          message="Once you run a sync from Tally, each run's steps, counts, and any errors appear here."
          icon="history"
        >
          <button type="button" (click)="startSyncRequested.emit()">
            <span class="material-symbols-outlined" aria-hidden="true">sync</span> Go to Run sync
          </button>
        </app-page-gate>
      } @else {
        <section class="panel" aria-labelledby="history-runs-title">
          <header class="panel-header-split">
            <div>
              <h2 class="panel-title" id="history-runs-title">Past sync runs</h2>
              <p class="panel-subtitle">Most recent first. Select a run to inspect per-step counts.</p>
            </div>
            <button class="button-quiet button-small" type="button" (click)="loadRuns()">
              <span class="material-symbols-outlined" aria-hidden="true">refresh</span> Refresh
            </button>
          </header>
          <div class="table-scroll" tabindex="0" role="region" aria-labelledby="history-runs-title">
            <table class="data-table">
              <thead>
                <tr>
                  <th scope="col">Run</th>
                  <th scope="col">Started</th>
                  <th scope="col">Company</th>
                  <th scope="col">Period</th>
                  <th scope="col">Status</th>
                  <th scope="col" class="num">Ledgers</th>
                  <th scope="col" class="num">Vouchers</th>
                </tr>
              </thead>
              <tbody>
                @for (run of runs(); track run.id) {
                  <tr
                    class="history-row"
                    [class.history-row-selected]="selectedId() === run.id"
                    (click)="selectRun(run.id)"
                    tabindex="0"
                    [attr.aria-expanded]="selectedId() === run.id"
                    (keydown.enter)="selectRun(run.id)"
                    (keydown.space)="$event.preventDefault(); selectRun(run.id)"
                  >
                    <td class="mono"><strong>#{{ run.id }}</strong></td>
                    <td>{{ formatDateTime(run.started_at) }}</td>
                    <td>{{ run.company_name || '—' }}</td>
                    <td class="mono">{{ run.from_date }} → {{ run.to_date }}</td>
                    <td>
                      <span class="status-pill status-{{ run.status }}">{{
                        statusLabel(run.status)
                      }}</span>
                    </td>
                    <td class="num mono">{{ countFor(run, 'ledgers') }}</td>
                    <td class="num mono">{{ countFor(run, 'vouchers') }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </section>

        @if (selectedId() !== null) {
          <section class="panel" aria-labelledby="history-detail-title">
            <header class="panel-header-split">
              <div>
                <h2 class="panel-title" id="history-detail-title">
                  Run #{{ selectedId() }} — step details
                </h2>
                <p class="panel-subtitle">
                  @if (detail(); as run) {
                    {{ run.company_name || 'No company recorded' }} · {{ run.from_date }} →
                    {{ run.to_date }} · Tally {{ run.tally_host }}:{{ run.tally_port }} · Started
                    {{ formatDateTime(run.started_at) }}@if (run.finished_at) { · Finished
                    {{ formatDateTime(run.finished_at) }}}
                  }
                </p>
              </div>
              <button
                class="button-quiet button-small"
                type="button"
                (click)="selectedId.set(null); detail.set(null)"
              >
                Close
              </button>
            </header>
            <div class="panel-content">
              @if (detailLoading()) {
                <p class="history-loading" role="status" aria-live="polite" aria-busy="true">
                  <span class="spinner" aria-hidden="true"></span> Loading run detail…
                </p>
              } @else if (detailError(); as error) {
                <div class="alert-banner alert-error" role="alert">
                  <div class="alert-content">{{ error }}</div>
                </div>
              } @else if (detail(); as run) {
                @if (run.error) {
                  <div class="alert-banner alert-error history-alert" role="alert">
                    <div class="alert-content">{{ run.error }}</div>
                  </div>
                }
                <app-sync-steps [steps]="run.steps" />
              }
            </div>
          </section>
        }
      }
    </div>
  `,
  styles: `
    .history-stack {
      display: grid;
      gap: 16px;
      max-width: 68rem;
    }

    .history-loading {
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 0.8rem;
    }

    .history-row {
      cursor: pointer;
    }

    .history-row:hover td {
      background: #fbf8f0;
    }

    .history-row.history-row-selected td {
      background: #f7eed8;
    }

    .history-row:focus-visible {
      outline: 2px solid #b99b4a;
      outline-offset: -2px;
    }

    .history-alert {
      margin-bottom: 12px;
    }
  `,
})
export class SyncHistoryPanel {
  private readonly syncService = inject(SyncService);
  private readonly destroyRef = inject(DestroyRef);

  readonly refreshTrigger = input(0);
  readonly startSyncRequested = output<void>();

  readonly runs = signal<SyncRun[]>([]);
  readonly loading = signal(true);
  readonly loadError = signal<string | null>(null);
  readonly selectedId = signal<number | null>(null);
  readonly detail = signal<SyncRun | null>(null);
  readonly detailLoading = signal(false);
  readonly detailError = signal<string | null>(null);

  private detailSubscription: Subscription | null = null;

  protected readonly statusLabel = statusLabel;
  protected readonly formatDateTime = formatDateTime;

  constructor() {
    effect(() => {
      void this.refreshTrigger();
      untracked(() => this.loadRuns());
    });
  }

  loadRuns(): void {
    this.loading.set(this.runs().length === 0);
    this.loadError.set(null);
    this.syncService
      .list(50)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (runs) => {
          this.loading.set(false);
          this.runs.set(runs);
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.loadError.set(
            err.status === 0
              ? 'Could not reach the Langhar app. Check that the backend is running.'
              : 'Could not load the sync history. Please try again.',
          );
        },
      });
  }

  selectRun(runId: number): void {
    this.detailSubscription?.unsubscribe();
    this.detailSubscription = null;

    if (this.selectedId() === runId) {
      this.selectedId.set(null);
      this.detail.set(null);
      this.detailLoading.set(false);
      this.detailError.set(null);
      return;
    }

    this.selectedId.set(runId);
    this.detailError.set(null);

    const cached = this.runs().find((r) => r.id === runId);
    if (cached && cached.status !== 'running') {
      this.detail.set(cached);
      this.detailLoading.set(false);
      return;
    }

    this.detail.set(cached ?? null);
    this.detailLoading.set(!cached);
    this.detailSubscription = this.syncService
      .get(runId)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (run) => {
          this.detailLoading.set(false);
          if (this.selectedId() === runId) this.detail.set(run);
          this.runs.update((list) => list.map((item) => (item.id === run.id ? run : item)));
        },
        error: (err: HttpErrorResponse) => {
          this.detailLoading.set(false);
          this.detailError.set(
            err.status === 404
              ? 'That sync run no longer exists.'
              : 'Could not load that sync run. Please try again.',
          );
        },
      });
  }

  countFor(run: SyncRun, key: string): string {
    const value = run.counts?.[key];
    return typeof value === 'number' ? String(value) : '—';
  }
}
