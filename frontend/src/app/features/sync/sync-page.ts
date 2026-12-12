import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { EMPTY, Subscription, catchError, filter, interval, switchMap, takeWhile } from 'rxjs';
import { SyncRun } from '../../core/models/sync.model';
import { SyncService } from '../../core/services/sync.service';
import { TallyConfigService } from '../../core/services/tally-config.service';
import { extractApiErrorMessage } from '../../core/utils/api-error';
import { formatDateTime, statusLabel } from '../../core/utils/sync-format';
import { handleTablistKeydown } from '../../core/utils/tablist-utils';
import { SyncSteps } from '../../shared/components/sync-steps/sync-steps';
import { BackupPanel } from './backup-panel';
import { SyncHistoryPanel } from './sync-history-panel';

export type SyncTab = 'run' | 'history' | 'backup';
const TABS: readonly SyncTab[] = ['run', 'history', 'backup'];

function toISODate(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function financialYearStartISO(today = new Date()): string {
  const year = today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
  return `${year}-04-01`;
}

/** Monday of today's week (ISO weeks start on Monday), as a local ISO date. */
function weekStartISO(today = new Date()): string {
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const daysSinceMonday = (start.getDay() + 6) % 7;
  start.setDate(start.getDate() - daysSinceMonday);
  return toISODate(start);
}

@Component({
  selector: 'app-sync-page',
  standalone: true,
  imports: [FormsModule, RouterLink, SyncSteps, SyncHistoryPanel, BackupPanel],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './sync-page.css',
  templateUrl: './sync-page.html',
})
export class SyncPage {
  readonly tallyConfigService = inject(TallyConfigService);
  private readonly syncService = inject(SyncService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  readonly activeTab = signal<SyncTab>('run');
  readonly historyRefreshTick = signal(0);

  readonly fromDate = signal(financialYearStartISO());
  readonly toDate = signal(toISODate(new Date()));
  readonly allHistory = signal(false);
  readonly currentRun = signal<SyncRun | null>(null);
  readonly starting = signal(false);
  readonly stopping = signal(false);
  readonly loadingLastRun = signal(true);
  readonly generalError = signal<string | null>(null);

  private pollSubscription: Subscription | null = null;

  readonly isRunning = computed(() => this.currentRun()?.status === 'running');

  readonly canStart = computed(
    () =>
      this.tallyConfigService.isConfigured() &&
      !this.isRunning() &&
      !this.starting() &&
      this.windowValid(),
  );

  readonly blockedHint = computed<string | null>(() => {
    if (this.isRunning()) return 'A sync run is already in progress.';
    if (this.starting()) return 'Starting the sync run…';
    if (!this.tallyConfigService.isConfigured())
      return 'Configure the Tally Prime connection in Settings first.';
    if (!this.windowValid()) return 'The start date must be on or before the end date.';
    return null;
  });

  protected readonly statusLabel = statusLabel;
  protected readonly formatDateTime = formatDateTime;

  constructor() {
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      const tab = params.get('tab') as SyncTab | null;
      if (tab && TABS.includes(tab)) {
        this.activeTab.set(tab);
      }
    });

    this.tallyConfigService
      .ensureLoaded()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ error: () => {} });
    this.loadLastRun();
  }

  setTab(tab: SyncTab): void {
    this.activeTab.set(tab);
    if (tab === 'history') {
      this.historyRefreshTick.update((n) => n + 1);
    }
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { tab },
      queryParamsHandling: 'merge',
      replaceUrl: true,
    });
  }

  onTablistKeydown(event: KeyboardEvent): void {
    handleTablistKeydown(event, TABS, this.activeTab(), (tab) => this.setTab(tab));
  }

  applyWindowPreset(preset: 'today' | 'week' | 'fy' | 'month' | 'last30' | 'all'): void {
    const today = new Date();
    const end = toISODate(today);
    if (preset === 'all') {
      this.allHistory.set(true);
      this.fromDate.set('');
      this.toDate.set(end);
      return;
    }
    this.allHistory.set(false);
    if (preset === 'today') {
      this.fromDate.set(end);
    } else if (preset === 'week') {
      this.fromDate.set(weekStartISO(today));
    } else if (preset === 'fy') {
      this.fromDate.set(financialYearStartISO(today));
    } else if (preset === 'month') {
      this.fromDate.set(toISODate(new Date(today.getFullYear(), today.getMonth(), 1)));
    } else {
      const past = new Date(today);
      past.setDate(past.getDate() - 30);
      this.fromDate.set(toISODate(past));
    }
    this.toDate.set(end);
  }

  onFromDateChange(value: string): void {
    this.allHistory.set(false);
    this.fromDate.set(value);
  }

  start(): void {
    if (!this.canStart()) return;
    this.generalError.set(null);
    this.starting.set(true);
    this.syncService
      .start({
        from_date: this.allHistory() ? null : this.fromDate() || null,
        to_date: this.toDate() || null,
        all_history: this.allHistory(),
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (run) => {
          this.starting.set(false);
          this.currentRun.set(run);
          this.fromDate.set(run.from_date);
          this.toDate.set(run.to_date);
          this.pollRun(run.id);
        },
        error: (err: HttpErrorResponse) => {
          this.starting.set(false);
          this.generalError.set(
            extractApiErrorMessage(err, 'Could not start the sync run. Please try again.'),
          );
        },
      });
  }

  stop(): void {
    const run = this.currentRun();
    if (!run || run.status !== 'running' || this.stopping()) return;
    this.generalError.set(null);
    this.stopping.set(true);
    this.syncService
      .cancel(run.id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (updated) => {
          this.currentRun.set(updated);
          if (updated.status !== 'running') {
            this.stopping.set(false);
            this.pollSubscription?.unsubscribe();
            this.historyRefreshTick.update((n) => n + 1);
          }
        },
        error: (err: HttpErrorResponse) => {
          this.stopping.set(false);
          this.generalError.set(
            extractApiErrorMessage(err, 'Could not stop the sync run. Please try again.'),
          );
        },
      });
  }

  private windowValid(): boolean {
    const from = this.fromDate();
    const to = this.toDate();
    return !from || !to || from <= to;
  }

  private loadLastRun(): void {
    this.syncService
      .list(1)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (runs) => {
          this.loadingLastRun.set(false);
          const last = runs[0];
          if (last) {
            this.currentRun.set(last);
            this.fromDate.set(last.from_date);
            this.toDate.set(last.to_date);
            if (last.status === 'running') this.pollRun(last.id);
          }
        },
        error: () => {
          this.loadingLastRun.set(false);
        },
      });
  }

  private pollRun(runId: number): void {
    this.pollSubscription?.unsubscribe();
    let consecutiveErrors = 0;
    this.pollSubscription = interval(2000)
      .pipe(
        // Skip polls while the tab is hidden; resumes on the next tick once visible.
        filter(() => typeof document === 'undefined' || !document.hidden),
        switchMap(() =>
          this.syncService.get(runId).pipe(
            catchError(() => {
              consecutiveErrors += 1;
              if (consecutiveErrors >= 3) {
                this.pollSubscription?.unsubscribe();
              }
              return EMPTY;
            }),
          ),
        ),
        takeWhile((run) => run.status === 'running', true),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (run) => {
          consecutiveErrors = 0;
          this.currentRun.set(run);
          if (run.status !== 'running') {
            this.stopping.set(false);
            this.historyRefreshTick.update((n) => n + 1);
          }
        },
      });
  }
}
