import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import type { SaleRecord } from '../models/bill.model';
import { downloadBlob } from '../utils/download-utils';

@Injectable({ providedIn: 'root' })
export class BillService {
  private readonly http = inject(HttpClient);

  async generateInvoicePdf(sale: SaleRecord): Promise<Blob> {
    return firstValueFrom(
      this.http.post('/api/documents/invoice.pdf', sale, { responseType: 'blob' }),
    );
  }

  async generateDeliveryNotePdf(sale: SaleRecord): Promise<Blob> {
    return firstValueFrom(
      this.http.post('/api/documents/delivery-note.pdf', sale, { responseType: 'blob' }),
    );
  }

  async downloadPdf(sale: SaleRecord): Promise<void> {
    const blob = await this.generateInvoicePdf(sale);
    downloadBlob(blob, `invoice-${sale.voucherNumber || 'invoice'}.pdf`, 60000);
  }

  async downloadDeliveryNotePdf(sale: SaleRecord): Promise<void> {
    const blob = await this.generateDeliveryNotePdf(sale);
    downloadBlob(blob, `delivery-note-${sale.voucherNumber || 'challan'}.pdf`, 60000);
  }
}
