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
import { debounceTime } from 'rxjs';
import type { SaleRecord } from '../../core/models/bill.model';
import type { VoucherItem } from '../../core/models/tally-data.model';
import { mapVoucherToSaleRecord, normalizeVehicleNumber } from '../../core/services/bill.mapper';
import { BillService } from '../../core/services/bill.service';
import { DbConfigService } from '../../core/services/db-config.service';
import { TallyDataService } from '../../core/services/tally-data.service';
import { extractApiErrorMessage } from '../../core/utils/api-error';
import {
  DatePreset,
  computeDateRange,
  getPartyDisplayName as partyDisplayName,
  getVoucherTotal as voucherTotal,
  normalizeVoucherDate,
} from '../../core/utils/voucher-utils';
import { PageGate } from '../../shared/components/page-gate/page-gate';
import { TablePagination } from '../../shared/components/table-pagination/table-pagination';
import { PdfPreviewModal } from './pdf-preview-modal';
import { DrawerPdfAction, VoucherDetailDrawer } from './voucher-detail-drawer';

export type VoucherSortField = 'date' | 'voucher_number' | 'party' | 'amount' | 'items';
export type SortOrder = 'asc' | 'desc';
export const DEFAULT_VOUCHER_TYPES = ['RICE SALES', 'RICE SALES TAXABLE'] as const;
const DEFAULT_VOUCHER_TYPE_KEYS = DEFAULT_VOUCHER_TYPES.map((type) => type.toLowerCase());
type PdfAction =
  | 'view-invoice'
  | 'view-delivery-note'
  | 'download-invoice'
  | 'download-delivery-note';

interface IndexedVoucher {
  voucher: VoucherItem;
  haystack: string;
  dateKey: string;
  partyKey: string;
  voucherTypeKey: string;
  total: number;
  itemCount: number;
  voucherNumber: string;
}

const NUMERIC_LOCALE_COMPARE_OPTIONS: Intl.CollatorOptions = {
  numeric: true,
  sensitivity: 'base',
};

@Component({
  selector: 'app-vouchers-page',
  standalone: true,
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
  readonly dbConfigService = inject(DbConfigService);
  private readonly billService = inject(BillService);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly destroyRef = inject(DestroyRef);

  readonly loading = signal(true);
  readonly loadError = signal<string | null>(null);
  readonly pdfError = signal<string | null>(null);
  readonly lastLoadedAt = signal<Date | null>(null);

  readonly pdfPreviewUrl = signal<SafeResourceUrl | null>(null);
  readonly pdfPreviewTitle = signal('');
  readonly pdfPreviewFilename = signal('');
  private pdfObjectUrl: string | null = null;

  readonly generatingPdf = signal<{ action: PdfAction; voucher: VoucherItem } | null>(null);
  readonly isGeneratingPdf = computed(() => this.generatingPdf() !== null);
  readonly selectedVoucher = signal<VoucherItem | null>(null);

  readonly drawerPdfAction = computed<DrawerPdfAction | null>(() => {
    const current = this.generatingPdf();
    if (!current || current.voucher !== this.selectedVoucher()) return null;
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
  readonly filterDatePreset = signal<DatePreset>('all');
  readonly filterFromDate = signal('');
  readonly filterToDate = signal('');
  readonly sortField = signal<VoucherSortField>('date');
  readonly sortOrder = signal<SortOrder>('desc');

  readonly pageSize = signal(25);
  readonly currentPage = signal(1);

  private readonly voucherIndex = computed<IndexedVoucher[]>(() => {
    return this.tallyDataService.vouchers().map((v) => {
      const partyName = this.getPartyDisplayName(v);
      const items = this.getVoucherItems(v);
      const haystack = [
        v.voucher_number || '',
        v.voucher_type || '',
        partyName,
        v.vehicle_number || '',
        v.guid || '',
        v.party?.state || '',
        v.party?.gstin || '',
        v.narration || '',
        ...items.map((i) => i.item_name || ''),
      ]
        .join('\n')
        .toLowerCase();
      return {
        voucher: v,
        haystack,
        dateKey: normalizeVoucherDate(v.date),
        partyKey: partyName.toLowerCase(),
        voucherTypeKey: (v.voucher_type || '').toLowerCase(),
        total: this.getVoucherTotal(v),
        itemCount: items.length,
        voucherNumber: v.voucher_number || '',
      };
    });
  });

  readonly distinctPartiesCount = computed(() => {
    const set = new Set<string>();
    this.voucherIndex().forEach((vm) => set.add(vm.partyKey));
    return set.size;
  });

  readonly vehiclesCount = computed(() => {
    return this.tallyDataService.vouchers().filter((v) => this.hasVehicleNumber(v)).length;
  });

  readonly activeFilterCount = computed(() => {
    let count = 0;
    if (this.voucherSearch().trim()) count++;
    if (!this.isDefaultVoucherTypeSelection()) count++;
    if (this.filterDatePreset() !== 'all') count++;
    return count;
  });

  private readonly filteredIndexedVouchers = computed<IndexedVoucher[]>(() => {
    let list = this.voucherIndex();

    const selectedTypes = this.filterVoucherTypes();
    if (selectedTypes.length > 0) {
      const allowed = new Set(selectedTypes);
      list = list.filter((vm) => allowed.has(vm.voucherTypeKey));
    }

    const query = this.searchQuery().toLowerCase().trim();
    if (query) {
      list = list.filter((vm) => vm.haystack.includes(query));
    }

    const preset = this.filterDatePreset();
    if (preset !== 'all') {
      const from = this.filterFromDate();
      const to = this.filterToDate();
      list = list.filter((vm) => {
        const vDate = vm.dateKey;
        if (!vDate) return true;
        if (from && vDate < from) return false;
        if (to && vDate > to) return false;
        return true;
      });
    }

    const field = this.sortField();
    const order = this.sortOrder();

    return [...list].sort((a, b) => {
      let cmp = 0;
      if (field === 'date') {
        cmp = a.dateKey.localeCompare(b.dateKey);
        if (cmp === 0) {
          cmp = a.voucherNumber.localeCompare(
            b.voucherNumber,
            undefined,
            NUMERIC_LOCALE_COMPARE_OPTIONS,
          );
        }
      } else if (field === 'voucher_number') {
        cmp = a.voucherNumber.localeCompare(
          b.voucherNumber,
          undefined,
          NUMERIC_LOCALE_COMPARE_OPTIONS,
        );
      } else if (field === 'party') {
        cmp = a.partyKey.localeCompare(b.partyKey);
      } else if (field === 'amount') {
        cmp = a.total - b.total;
      } else if (field === 'items') {
        cmp = a.itemCount - b.itemCount;
      }
      return order === 'asc' ? cmp : -cmp;
    });
  });

  readonly filteredVouchers = computed(() =>
    this.filteredIndexedVouchers().map((vm) => vm.voucher),
  );

  readonly totalVouchersAmount = computed(() => {
    return this.filteredIndexedVouchers().reduce((acc, vm) => acc + vm.total, 0);
  });

  readonly averageVoucherAmount = computed(() => {
    const list = this.filteredVouchers();
    if (list.length === 0) return 0;
    return this.totalVouchersAmount() / list.length;
  });

  readonly totalPages = computed(() => {
    const sz = this.pageSize();
    return Math.max(1, Math.ceil(this.filteredVouchers().length / sz));
  });

  readonly paginatedVouchers = computed(() => {
    const list = this.filteredVouchers();
    const sz = this.pageSize();
    const page = Math.min(Math.max(1, this.currentPage()), this.totalPages());
    const start = (page - 1) * sz;
    return list.slice(start, start + sz);
  });

  constructor() {
    toObservable(this.voucherSearch)
      .pipe(debounceTime(200), takeUntilDestroyed(this.destroyRef))
      .subscribe((value) => this.searchQuery.set(value));

    this.dbConfigService.ensureLoaded().pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: () => this.loadVouchers(),
      error: () => this.loadVouchers(),
    });
  }

  loadVouchers(): void {
    this.loading.set(true);
    this.loadError.set(null);
    this.tallyDataService
      .getVouchers()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.loading.set(false);
          this.lastLoadedAt.set(new Date());
        },
        error: (err: HttpErrorResponse) => {
          this.loading.set(false);
          this.loadError.set(
            extractApiErrorMessage(err, 'Could not load synced vouchers from Firestore.'),
          );
        },
      });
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
    this.filterDatePreset.set('all');
    this.filterFromDate.set('');
    this.filterToDate.set('');
    this.currentPage.set(1);
  }

  openVoucherDetail(voucher: VoucherItem): void {
    this.selectedVoucher.set(voucher);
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
    const link = document.createElement('a');
    link.href = this.pdfObjectUrl;
    link.download = this.pdfPreviewFilename();
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }

  ngOnDestroy(): void {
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
    return current?.action === action && current.voucher === voucher;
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
      const sale = mapVoucherToSaleRecord(voucher);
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
