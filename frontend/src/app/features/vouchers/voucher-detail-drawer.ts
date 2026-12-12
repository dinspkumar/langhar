import { DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  effect,
  inject,
  input,
  output,
  viewChild,
} from '@angular/core';
import type { VoucherItem } from '../../core/models/tally-data.model';
import { normalizeVehicleNumber } from '../../core/services/bill.mapper';
import { attachLightDismissFallback } from '../../core/utils/dialog-utils';
import { getPartyDisplayName, getVoucherTotal } from '../../core/utils/voucher-utils';

export type DrawerPdfAction = 'download-invoice' | 'download-delivery-note';

@Component({
  selector: 'app-voucher-detail-drawer',
  imports: [DecimalPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './voucher-detail-drawer.css',
  templateUrl: './voucher-detail-drawer.html',
})
export class VoucherDetailDrawer {
  readonly voucher = input<VoucherItem | null>(null);
  readonly isGeneratingPdf = input(false);
  readonly activePdfAction = input<DrawerPdfAction | null>(null);

  readonly closed = output<void>();
  readonly downloadInvoice = output<VoucherItem>();
  readonly downloadDeliveryNote = output<VoucherItem>();

  private readonly dialogRef = viewChild<ElementRef<HTMLDialogElement>>('drawerDialog');
  private readonly destroyRef = inject(DestroyRef);
  private cleanupLightDismiss: (() => void) | null = null;

  constructor() {
    this.destroyRef.onDestroy(() => {
      this.cleanupLightDismiss?.();
      this.cleanupLightDismiss = null;
    });
    effect(() => {
      const current = this.voucher();
      const dialog = this.dialogRef()?.nativeElement;
      if (!dialog) return;

      if (current && !dialog.open) {
        dialog.showModal();
        this.cleanupLightDismiss?.();
        this.cleanupLightDismiss = attachLightDismissFallback(dialog, () => this.requestClose());
      } else if (!current && dialog.open) {
        this.cleanupLightDismiss?.();
        this.cleanupLightDismiss = null;
        dialog.close();
      }
    });
  }

  requestClose(): void {
    const dialog = this.dialogRef()?.nativeElement;
    if (dialog?.open) {
      dialog.close();
    } else {
      this.closed.emit();
    }
  }

  onNativeClose(): void {
    this.cleanupLightDismiss?.();
    this.cleanupLightDismiss = null;
    if (this.voucher() !== null) {
      this.closed.emit();
    }
  }

  getVoucherTotal(v: VoucherItem): number {
    return getVoucherTotal(v);
  }

  getPartyDisplayName(v: VoucherItem): string {
    return getPartyDisplayName(v);
  }

  getVoucherItems(v: VoucherItem) {
    return v.inventory_entries || [];
  }

  hasVehicleNumber(v: VoucherItem): boolean {
    return normalizeVehicleNumber(v.vehicle_number) !== undefined;
  }
}
