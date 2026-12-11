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
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Observable, forkJoin, tap } from 'rxjs';
import {
  MasterGroup,
  SyncedCompany,
  TallyLedger,
  TallyOverviewResponse,
  TallyStockItem,
  TallyUnit,
  TrialBalanceLine,
  TrialBalancePeriod,
} from '../../core/models/tally-data.model';
import { TallyDataService } from '../../core/services/tally-data.service';
import { extractApiErrorMessage } from '../../core/utils/api-error';
import { formatDateTime } from '../../core/utils/sync-format';
import { handleTablistKeydown } from '../../core/utils/tablist-utils';
import { PageGate } from '../../shared/components/page-gate/page-gate';
import { LedgersTab } from './ledgers-tab';
import { MastersTab } from './masters-tab';
import { StockItemsTab } from './stock-items-tab';
import { TrialBalanceTab } from './trial-balance-tab';

export type AccountingTab = 'trial-balance' | 'ledgers' | 'stock-items' | 'masters';
const TABS: readonly AccountingTab[] = ['trial-balance', 'ledgers', 'stock-items', 'masters'];

@Component({
  selector: 'app-accounting-page',
  standalone: true,
  imports: [RouterLink, PageGate, TrialBalanceTab, LedgersTab, StockItemsTab, MastersTab],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './accounting-page.css',
  templateUrl: './accounting-page.html',
})
export class AccountingPage {
  private readonly tallyDataService = inject(TallyDataService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  readonly loading = signal(true);
  readonly tabLoading = signal<AccountingTab | null>(null);
  readonly loadError = signal<string | null>(null);
  readonly activeTab = signal<AccountingTab>('trial-balance');
  readonly tbLoaded = signal(false);
  private readonly loadedTabs = new Set<AccountingTab>();

  readonly overview = signal<TallyOverviewResponse | null>(null);

  readonly tbLines = signal<TrialBalanceLine[]>([]);
  readonly tbPeriods = signal<TrialBalancePeriod[]>([]);
  readonly tbPeriodKey = signal('');
  readonly tbTotals = signal({
    opening_balance: 0,
    debit: 0,
    credit: 0,
    closing_balance: 0,
  });

  readonly ledgers = signal<TallyLedger[]>([]);
  readonly ledgerGroups = signal<string[]>([]);

  readonly stockItems = signal<TallyStockItem[]>([]);
  readonly stockGroups = signal<string[]>([]);

  readonly companies = signal<SyncedCompany[]>([]);
  readonly masterLedgerGroups = signal<MasterGroup[]>([]);
  readonly masterStockGroups = signal<MasterGroup[]>([]);
  readonly units = signal<TallyUnit[]>([]);
  readonly godowns = signal<MasterGroup[]>([]);

  readonly hasAnyData = computed(() => {
    const counts = this.overview()?.counts;
    if (!counts) return false;
    return Object.values(counts).some((count) => count > 0);
  });

  protected readonly formatDateTime = formatDateTime;

  constructor() {
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      const tab = params.get('tab') as AccountingTab | null;
      if (tab && TABS.includes(tab) && tab !== this.activeTab()) {
        this.activeTab.set(tab);
        this.ensureTabLoaded(tab);
      }
    });

    this.loadAll();
  }

  loadAll(): void {
    this.loading.set(true);
    this.loadError.set(null);
    this.loadedTabs.clear();
    this.tbLoaded.set(false);
    const currentTab = this.activeTab();

    forkJoin({
      overview: this.tallyDataService.getOverview(),
      tabData: this.fetchTab$(currentTab),
    })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ overview }) => {
          this.overview.set(overview);
          this.loadedTabs.add(currentTab);
          this.loading.set(false);
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.loadError.set(
            extractApiErrorMessage(err, 'Could not load synced Tally data from SQLite.'),
          );
        },
      });
  }

  private ensureTabLoaded(tab: AccountingTab): void {
    if (this.loadedTabs.has(tab) || this.loading()) return;
    this.tabLoading.set(tab);
    this.fetchTab$(tab)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.loadedTabs.add(tab);
          if (this.tabLoading() === tab) this.tabLoading.set(null);
        },
        error: (err: HttpErrorResponse) => {
          if (this.tabLoading() === tab) this.tabLoading.set(null);
          this.loadError.set(
            extractApiErrorMessage(err, 'Could not load synced Tally data from SQLite.'),
          );
        },
      });
  }

  private fetchTab$(tab: AccountingTab): Observable<unknown> {
    if (tab === 'trial-balance') {
      return this.tallyDataService.getTrialBalance().pipe(
        tap((tb) => {
          this.tbLines.set(tb.lines);
          this.tbPeriods.set(tb.periods);
          this.tbPeriodKey.set(
            tb.period_from || tb.period_to ? `${tb.period_from}|${tb.period_to}` : '',
          );
          this.tbTotals.set(tb.totals);
          this.tbLoaded.set(true);
        }),
      );
    }
    if (tab === 'ledgers') {
      return this.tallyDataService.getLedgers().pipe(
        tap((ledgers) => {
          this.ledgers.set(ledgers.ledgers);
          this.ledgerGroups.set(ledgers.groups);
        }),
      );
    }
    if (tab === 'stock-items') {
      return this.tallyDataService.getStockItems().pipe(
        tap((stockItems) => {
          this.stockItems.set(stockItems.stock_items);
          this.stockGroups.set(stockItems.groups);
        }),
      );
    }
    return this.tallyDataService.getMasters().pipe(
      tap((masters) => {
        this.companies.set(masters.companies);
        this.masterLedgerGroups.set(masters.ledger_groups);
        this.masterStockGroups.set(masters.stock_groups);
        this.units.set(masters.units);
        this.godowns.set(masters.godowns);
      }),
    );
  }

  setTab(tab: AccountingTab): void {
    this.activeTab.set(tab);
    this.ensureTabLoaded(tab);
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

  onPeriodChange(key: string): void {
    this.tbPeriodKey.set(key);
    const [from, to] = key.split('|');
    this.tallyDataService
      .getTrialBalance(from, to)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (tb) => {
          this.tbLines.set(tb.lines);
          this.tbTotals.set(tb.totals);
        },
      });
  }

  count(key: string): number {
    return this.overview()?.counts?.[key] ?? 0;
  }
}
