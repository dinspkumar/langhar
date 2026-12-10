import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import type { SaleRecord } from '../models/bill.model';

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

  private saveBlob(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  async downloadPdf(sale: SaleRecord): Promise<void> {
    const blob = await this.generateInvoicePdf(sale);
    this.saveBlob(blob, `invoice-${sale.voucherNumber || 'invoice'}.pdf`);
  }

  async downloadDeliveryNotePdf(sale: SaleRecord): Promise<void> {
    const blob = await this.generateDeliveryNotePdf(sale);
    this.saveBlob(blob, `delivery-note-${sale.voucherNumber || 'challan'}.pdf`);
  }
}
