import { DatePipe, DecimalPipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnDestroy,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { DomSanitizer, SafeResourceUrl } from '@angular/platform-browser';
import { RouterLink } from '@angular/router';
import { triggerDownload } from '../../core/utils/download-utils';
import {
  EMPTY,
  Subject,
  Subscription,
  catchError,
  debounceTime,
  filter,
  firstValueFrom,
  interval,
  switchMap,
  takeWhile,
  throwError,
} from 'rxjs';
import type { SaleRecord } from '../../core/models/bill.model';
import type { VoucherItem, VoucherSummaryStats } from '../../core/models/tally-data.model';
import { mapVoucherToSaleRecord, normalizeVehicleNumber } from '../../core/services/bill.mapper';
import { BillService } from '../../core/services/bill.service';
import { SyncService } from '../../core/services/sync.service';
import { TallyDataService } from '../../core/services/tally-data.service';
import { extractApiErrorMessage } from '../../core/utils/api-error';
import {
  DatePreset,
  computeDateRange,
  getPartyDisplayName as partyDisplayName,
  getVoucherTotal as voucherTotal,
} from '../../core/utils/voucher-utils';
import { PageGate } from '../../shared/components/page-gate/page-gate';
import { TablePagination } from '../../shared/components/table-pagination/table-pagination';
import { PdfPreviewModal } from './pdf-preview-modal';
import { DrawerPdfAction, VoucherDetailDrawer } from './voucher-detail-drawer';

export type VoucherSortField = 'date' | 'voucher_number' | 'party' | 'amount' | 'items';
export type SortOrder = 'asc' | 'desc';
export const DEFAULT_VOUCHER_TYPES = ['RICE SALES', 'RICE SALES TAXABLE'] as const;
const DEFAULT_VOUCHER_TYPE_KEYS = DEFAULT_VOUCHER_TYPES.map((type) => type.toLowerCase());
const DEFAULT_DATE_PRESET = 'today' as const;
type PdfAction =
  | 'view-invoice'
  | 'view-delivery-note'
  | 'download-invoice'
  | 'download-delivery-note';

@Component({
  selector: 'app-vouchers-page',
  imports: [
    DatePipe,
    DecimalPipe,
    FormsModule,
    RouterLink,
    PageGate,
    TablePagination,
    VoucherDetailDrawer,
    PdfPreviewModal,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './vouchers-page.css',
  templateUrl: './vouchers-page.html',
})
export class VouchersPage implements OnDestroy {
  readonly tallyDataService = inject(TallyDataService);
  private readonly syncService = inject(SyncService);
  private readonly billService = inject(BillService);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly destroyRef = inject(DestroyRef);

  readonly loading = signal(true);
  readonly refreshing = signal(false);
  readonly syncingToday = signal(false);
  readonly loadError = signal<string | null>(null);
  readonly pdfError = signal<string | null>(null);
  readonly syncError = signal<string | null>(null);
  readonly lastLoadedAt = signal<Date | null>(null);
  private readonly detailCache = new Map<string, VoucherItem>();
  private readonly reloadTrigger$ = new Subject<void>();
  private syncPollSubscription: Subscription | null = null;

  readonly pdfPreviewUrl = signal<SafeResourceUrl | null>(null);
  readonly pdfPreviewTitle = signal('');
  readonly pdfPreviewFilename = signal('');
  private pdfObjectUrl: string | null = null;

  readonly generatingPdf = signal<{ action: PdfAction; voucher: VoucherItem } | null>(null);
  readonly isGeneratingPdf = computed(() => this.generatingPdf() !== null);
  readonly selectedVoucher = signal<VoucherItem | null>(null);

  readonly drawerPdfAction = computed<DrawerPdfAction | null>(() => {
    const current = this.generatingPdf();
    const selected = this.selectedVoucher();
    if (!current || !selected) return null;
    if (this.voucherKey(current.voucher) !== this.voucherKey(selected)) return null;
    if (
      current.action === 'download-invoice' ||
      current.action === 'download-delivery-note'
    ) {
      return current.action;
    }
    return null;
  });

  readonly voucherSearch = signal('');
  readonly searchQuery = signal('');
  readonly filterVoucherTypes = signal<string[]>([...DEFAULT_VOUCHER_TYPE_KEYS]);
  readonly filterDatePreset = signal<DatePreset>(DEFAULT_DATE_PRESET);
  readonly filterFromDate = signal(computeDateRange(DEFAULT_DATE_PRESET).from);
  readonly filterToDate = signal(computeDateRange(DEFAULT_DATE_PRESET).to);
  readonly sortField = signal<VoucherSortField>('date');
  readonly sortOrder = signal<SortOrder>('desc');

  readonly pageSize = signal(25);
  readonly currentPage = signal(1);

  readonly totalMatching = signal(0);
  readonly totalSynced = signal(0);
  readonly summaryStats = signal<VoucherSummaryStats>({
    total_amount: 0,
    distinct_parties: 0,
    vehicles_count: 0,
  });

  readonly distinctPartiesCount = computed(() => this.summaryStats().distinct_parties);
  readonly vehiclesCount = computed(() => this.summaryStats().vehicles_count);
  readonly totalVouchersAmount = computed(() => this.summaryStats().total_amount);

  readonly averageVoucherAmount = computed(() => {
    const count = this.totalMatching();
    if (count === 0) return 0;
    return this.totalVouchersAmount() / count;
  });

  readonly activeFilterCount = computed(() => {
    let count = 0;
    if (this.voucherSearch().trim()) count++;
    if (!this.isDefaultVoucherTypeSelection()) count++;
    if (this.filterDatePreset() !== DEFAULT_DATE_PRESET) count++;
    return count;
  });

  private readonly queryParams = computed(() => ({
    from_date: this.filterDatePreset() !== 'all' ? this.filterFromDate() || undefined : undefined,
    to_date: this.filterDatePreset() !== 'all' ? this.filterToDate() || undefined : undefined,
    voucher_types: this.filterVoucherTypes(),
    q: this.searchQuery().trim() || undefined,
    sort: this.sortField(),
    order: this.sortOrder(),
    page: this.currentPage(),
    page_size: this.pageSize(),
  }));

  constructor() {
    toObservable(this.voucherSearch)
      .pipe(debounceTime(200), takeUntilDestroyed(this.destroyRef))
      .subscribe((value) => {
        this.searchQuery.set(value);
        this.currentPage.set(1);
      });

    toObservable(this.queryParams)
      .pipe(
        switchMap((params) => {
          this.refreshing.set(true);
          this.loadError.set(null);
          return this.tallyDataService.getVouchers(params);
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (res) => {
          this.totalMatching.set(res.total);
          this.totalSynced.set(res.total_synced ?? res.total);
          this.summaryStats.set(
            res.summary ?? {
              total_amount: 0,
              distinct_parties: 0,
              vehicles_count: 0,
            },
          );
          this.loading.set(false);
          this.refreshing.set(false);
          this.lastLoadedAt.set(new Date());
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.refreshing.set(false);
          this.loadError.set(
            extractApiErrorMessage(err, 'Could not load synced vouchers.'),
          );
        },
      });

    this.reloadTrigger$
      .pipe(
        switchMap(() => {
          this.refreshing.set(true);
          this.loadError.set(null);
          return this.tallyDataService.getVouchers(this.queryParams());
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (res) => {
          this.totalMatching.set(res.total);
          this.totalSynced.set(res.total_synced ?? res.total);
          this.summaryStats.set(
            res.summary ?? {
              total_amount: 0,
              distinct_parties: 0,
              vehicles_count: 0,
            },
          );
          this.loading.set(false);
          this.refreshing.set(false);
          this.lastLoadedAt.set(new Date());
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.refreshing.set(false);
          this.loadError.set(
            extractApiErrorMessage(err, 'Could not load synced vouchers.'),
          );
        },
      });
  }

  loadVouchers(): void {
    this.detailCache.clear();
    this.reloadTrigger$.next();
  }

  /**
   * Refresh button: sync today's data from Tally first (the daily sync),
   * then reload vouchers from SQLite so new vouchers appear here.
   * If a sync is already running (e.g. the startup auto-sync), wait for
   * that run instead of starting another one.
   */
  refreshFromTally(): void {
    if (this.syncingToday()) return;
    this.syncError.set(null);
    this.syncingToday.set(true);

    const today = computeDateRange('today');
    this.syncService
      .start({ from_date: today.from, to_date: today.to, all_history: false })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (run) => this.pollTodaySync(run.id),
        error: (err: HttpErrorResponse) => {
          if (err.status === 409) {
            this.pollRunningSync();
            return;
          }
          this.finishTodaySync(
            extractApiErrorMessage(
              err,
              "Could not sync today's data from Tally. Showing already-synced vouchers.",
            ),
          );
        },
      });
  }

  /** A sync run is already in progress: poll the latest running run. */
  private pollRunningSync(): void {
    this.syncService
      .list(1)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (runs) => {
          const running = runs.find((run) => run.status === 'running');
          if (running) {
            this.pollTodaySync(running.id);
          } else {
            this.finishTodaySync(
              'A sync run is already in progress. Showing already-synced vouchers.',
            );
          }
        },
        error: () => {
          this.finishTodaySync(
            'A sync run is already in progress. Showing already-synced vouchers.',
          );
        },
      });
  }

  private pollTodaySync(runId: number): void {
    this.syncPollSubscription?.unsubscribe();
    let consecutiveErrors = 0;
    this.syncPollSubscription = interval(2000)
      .pipe(
        // Skip polls while the tab is hidden; resumes on the next tick once visible.
        filter(() => typeof document === 'undefined' || !document.hidden),
        switchMap(() =>
          this.syncService.get(runId).pipe(
            catchError((err: HttpErrorResponse) => {
              consecutiveErrors += 1;
              return consecutiveErrors >= 3 ? throwError(() => err) : EMPTY;
            }),
          ),
        ),
        takeWhile((run) => run.status === 'running', true),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (run) => {
          consecutiveErrors = 0;
          if (run.status === 'running') return;
          if (run.status === 'succeeded') {
            this.finishTodaySync();
          } else if (run.status === 'partial') {
            this.finishTodaySync(
              run.error ||
                "Today's sync finished with some errors. Showing the vouchers that did sync.",
            );
          } else {
            this.finishTodaySync(
              run.error ||
                `Today's sync ${run.status}. Showing already-synced vouchers.`,
            );
          }
        },
        error: (err: HttpErrorResponse) => {
          this.finishTodaySync(
            extractApiErrorMessage(
              err,
              "Lost connection while syncing today's data from Tally. Showing already-synced vouchers.",
            ),
          );
        },
      });
  }

  private finishTodaySync(message?: string): void {
    if (!this.syncingToday()) return;
    this.syncPollSubscription?.unsubscribe();
    this.syncPollSubscription = null;
    this.syncingToday.set(false);
    if (message) this.syncError.set(message);
    // Reload from SQLite either way: a partial sync may have brought in
    // some of today's vouchers, and a failed sync leaves the list unchanged.
    this.loadVouchers();
  }

  setSort(field: VoucherSortField): void {
    if (this.sortField() === field) {
      this.sortOrder.update((o) => (o === 'asc' ? 'desc' : 'asc'));
    } else {
      this.sortField.set(field);
      this.sortOrder.set(
        field === 'date' || field === 'amount' || field === 'items' ? 'desc' : 'asc',
      );
    }
    this.currentPage.set(1);
  }

  isVoucherTypeSelected(type: string): boolean {
    return this.filterVoucherTypes().includes(type.toLowerCase());
  }

  private isDefaultVoucherTypeSelection(): boolean {
    const selected = this.filterVoucherTypes();
    if (selected.length !== DEFAULT_VOUCHER_TYPE_KEYS.length) return false;
    return DEFAULT_VOUCHER_TYPE_KEYS.every((key) => selected.includes(key));
  }

  selectAllVoucherTypes(): void {
    this.filterVoucherTypes.set([]);
    this.currentPage.set(1);
  }

  toggleVoucherTypeFilter(type: string): void {
    const key = type.toLowerCase();
    this.filterVoucherTypes.update((current) =>
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
    );
    this.currentPage.set(1);
  }

  setDateFilterPreset(preset: DatePreset): void {
    this.filterDatePreset.set(preset);
    if (preset !== 'custom') {
      const { from, to } = computeDateRange(preset);
      this.filterFromDate.set(from);
      this.filterToDate.set(to);
    }
    this.currentPage.set(1);
  }

  resetAllFilters(): void {
    this.voucherSearch.set('');
    this.searchQuery.set('');
    this.filterVoucherTypes.set([...DEFAULT_VOUCHER_TYPE_KEYS]);
    this.filterDatePreset.set(DEFAULT_DATE_PRESET);
    const { from, to } = computeDateRange(DEFAULT_DATE_PRESET);
    this.filterFromDate.set(from);
    this.filterToDate.set(to);
    this.currentPage.set(1);
  }

  private voucherKey(voucher: VoucherItem): string {
    return voucher.doc_id || voucher.external_id || voucher.guid;
  }

  private async resolveVoucherDetail(voucher: VoucherItem): Promise<VoucherItem> {
    if (voucher.inventory_entries !== undefined && voucher.ledger_entries !== undefined) {
      return voucher;
    }
    const key = this.voucherKey(voucher);
    const cached = this.detailCache.get(key);
    if (cached) return cached;
    const detail = await firstValueFrom(this.tallyDataService.getVoucherDetail(key));
    this.detailCache.set(key, detail);
    return detail;
  }

  async openVoucherDetail(voucher: VoucherItem): Promise<void> {
    this.selectedVoucher.set(voucher);
    try {
      const detail = await this.resolveVoucherDetail(voucher);
      if (
        this.selectedVoucher() &&
        this.voucherKey(this.selectedVoucher()!) === this.voucherKey(voucher)
      ) {
        this.selectedVoucher.set(detail);
      }
    } catch (err) {
      this.pdfError.set(
        err instanceof HttpErrorResponse
          ? extractApiErrorMessage(err, 'Could not load voucher details')
          : `Could not load voucher details: ${err instanceof Error ? err.message : String(err)}`,
      );
    }
  }

  closeVoucherDetail(): void {
    this.selectedVoucher.set(null);
  }

  closePdfPreview(): void {
    this.pdfPreviewUrl.set(null);
    this.pdfPreviewTitle.set('');
    this.pdfPreviewFilename.set('');
    if (this.pdfObjectUrl) URL.revokeObjectURL(this.pdfObjectUrl);
    this.pdfObjectUrl = null;
  }

  downloadPdfPreview(): void {
    if (!this.pdfObjectUrl || !this.pdfPreviewFilename()) return;
    triggerDownload(this.pdfObjectUrl, this.pdfPreviewFilename());
  }

  ngOnDestroy(): void {
    this.syncPollSubscription?.unsubscribe();
    this.closePdfPreview();
  }

  private showPdfPreview(blob: Blob, title: string, filename: string): void {
    this.closePdfPreview();
    this.pdfObjectUrl = URL.createObjectURL(blob);
    this.pdfPreviewUrl.set(this.sanitizer.bypassSecurityTrustResourceUrl(this.pdfObjectUrl));
    this.pdfPreviewTitle.set(title);
    this.pdfPreviewFilename.set(filename);
  }

  getVoucherTotal(voucher: VoucherItem): number {
    return voucherTotal(voucher);
  }

  getPartyDisplayName(voucher: VoucherItem): string {
    return partyDisplayName(voucher);
  }

  getVoucherItems(voucher: VoucherItem) {
    return voucher.inventory_entries || [];
  }

  hasVehicleNumber(voucher: VoucherItem): boolean {
    return normalizeVehicleNumber(voucher.vehicle_number) !== undefined;
  }

  isGeneratingPdfFor(action: PdfAction, voucher: VoucherItem): boolean {
    const current = this.generatingPdf();
    return (
      current?.action === action &&
      this.voucherKey(current.voucher) === this.voucherKey(voucher)
    );
  }

  private async runPdfAction(
    action: PdfAction,
    label: string,
    voucher: VoucherItem,
    operation: (sale: SaleRecord) => Promise<void>,
  ): Promise<void> {
    this.pdfError.set(null);
    try {
      this.generatingPdf.set({ action, voucher });
      const detail = await this.resolveVoucherDetail(voucher);
      const sale = mapVoucherToSaleRecord(detail);
      await operation(sale);
    } catch (err) {
      const msg =
        err instanceof HttpErrorResponse
          ? extractApiErrorMessage(err, label)
          : `${label}: ${err instanceof Error ? err.message : String(err)}`;
      this.pdfError.set(msg);
    } finally {
      this.generatingPdf.set(null);
    }
  }

  async viewVoucherPdf(voucher: VoucherItem): Promise<void> {
    await this.runPdfAction('view-invoice', 'Could not render PDF invoice', voucher, async (sale) => {
      const blob = await this.billService.generateInvoicePdf(sale);
      this.showPdfPreview(
        blob,
        `Invoice #${voucher.voucher_number || ''}`,
        `invoice-${voucher.voucher_number || 'invoice'}.pdf`,
      );
    });
  }

  async downloadVoucherPdf(voucher: VoucherItem): Promise<void> {
    await this.runPdfAction(
      'download-invoice',
      'Could not generate PDF invoice',
      voucher,
      async (sale) => {
        await this.billService.downloadPdf(sale);
      },
    );
  }

  async viewVoucherDeliveryNote(voucher: VoucherItem): Promise<void> {
    await this.runPdfAction(
      'view-delivery-note',
      'Could not render Delivery Note',
      voucher,
      async (sale) => {
        const blob = await this.billService.generateDeliveryNotePdf(sale);
        this.showPdfPreview(
          blob,
          `Delivery note #${voucher.voucher_number || ''}`,
          `delivery-note-${voucher.voucher_number || 'challan'}.pdf`,
        );
      },
    );
  }

  async downloadVoucherDeliveryNote(voucher: VoucherItem): Promise<void> {
    await this.runPdfAction(
      'download-delivery-note',
      'Could not generate Delivery Note PDF',
      voucher,
      async (sale) => {
        await this.billService.downloadDeliveryNotePdf(sale);
      },
    );
  }
}
