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
import { forkJoin } from 'rxjs';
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
import { DbConfigService } from '../../core/services/db-config.service';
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
  readonly dbConfigService = inject(DbConfigService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  readonly loading = signal(true);
  readonly loadError = signal<string | null>(null);
  readonly activeTab = signal<AccountingTab>('trial-balance');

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
      if (tab && TABS.includes(tab)) {
        this.activeTab.set(tab);
      }
    });

    this.dbConfigService.ensureLoaded().pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: () => this.loadAll(),
      error: () => this.loadAll(),
    });
  }

  loadAll(): void {
    this.loading.set(true);
    this.loadError.set(null);
    forkJoin({
      overview: this.tallyDataService.getOverview(),
      tb: this.tallyDataService.getTrialBalance(),
      ledgers: this.tallyDataService.getLedgers(),
      stockItems: this.tallyDataService.getStockItems(),
      masters: this.tallyDataService.getMasters(),
    })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ overview, tb, ledgers, stockItems, masters }) => {
          this.overview.set(overview);
          this.tbLines.set(tb.lines);
          this.tbPeriods.set(tb.periods);
          this.tbPeriodKey.set(
            tb.period_from || tb.period_to ? `${tb.period_from}|${tb.period_to}` : '',
          );
          this.tbTotals.set(tb.totals);

          this.ledgers.set(ledgers.ledgers);
          this.ledgerGroups.set(ledgers.groups);

          this.stockItems.set(stockItems.stock_items);
          this.stockGroups.set(stockItems.groups);

          this.companies.set(masters.companies);
          this.masterLedgerGroups.set(masters.ledger_groups);
          this.masterStockGroups.set(masters.stock_groups);
          this.units.set(masters.units);
          this.godowns.set(masters.godowns);

          this.loading.set(false);
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.loadError.set(
            extractApiErrorMessage(err, 'Could not load synced Tally data from Firestore.'),
          );
        },
      });
  }

  setTab(tab: AccountingTab): void {
    this.activeTab.set(tab);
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
