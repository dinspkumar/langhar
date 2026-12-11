import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { Observable, tap } from 'rxjs';
import { CompanyProfile, CompanyProfileUpdate } from '../models/company.model';
import {
  LedgersResponse,
  StockItemsResponse,
  TallyMastersResponse,
  TallyOverviewResponse,
  TrialBalanceResponse,
  VoucherItem,
  VouchersResponse,
} from '../models/tally-data.model';

@Injectable({ providedIn: 'root' })
export class TallyDataService {
  private readonly http = inject(HttpClient);

  readonly vouchers = signal<VoucherItem[]>([]);
  readonly voucherTypes = signal<string[]>([]);
  readonly overview = signal<TallyOverviewResponse | null>(null);

  getOverview(): Observable<TallyOverviewResponse> {
    return this.http
      .get<TallyOverviewResponse>('/api/tally/overview')
      .pipe(tap((data) => this.overview.set(data)));
  }

  getVouchers(filters?: {
    from_date?: string;
    to_date?: string;
    voucher_types?: string[];
    q?: string;
    sort?: string;
    order?: string;
    page?: number;
    page_size?: number;
  }): Observable<VouchersResponse> {
    let params = new HttpParams();
    if (filters?.from_date) params = params.set('from_date', filters.from_date);
    if (filters?.to_date) params = params.set('to_date', filters.to_date);
    for (const vType of filters?.voucher_types || []) {
      params = params.append('voucher_type', vType);
    }
    if (filters?.q) params = params.set('q', filters.q);
    if (filters?.sort) params = params.set('sort', filters.sort);
    if (filters?.order) params = params.set('order', filters.order);
    if (filters?.page !== undefined) params = params.set('page', String(filters.page));
    if (filters?.page_size !== undefined) {
      params = params.set('page_size', String(filters.page_size));
    }

    return this.http.get<VouchersResponse>('/api/tally/vouchers', { params }).pipe(
      tap((res) => {
        this.vouchers.set(res.vouchers || []);
        this.voucherTypes.set(res.voucher_types || []);
      }),
    );
  }

  getVoucherDetail(docId: string): Observable<VoucherItem> {
    return this.http.get<VoucherItem>(`/api/tally/vouchers/${encodeURIComponent(docId)}`);
  }

  getLedgers(): Observable<LedgersResponse> {
    return this.http.get<LedgersResponse>('/api/tally/ledgers');
  }

  getStockItems(): Observable<StockItemsResponse> {
    return this.http.get<StockItemsResponse>('/api/tally/stock-items');
  }

  getTrialBalance(periodFrom?: string, periodTo?: string): Observable<TrialBalanceResponse> {
    let params = new HttpParams();
    if (periodFrom) params = params.set('period_from', periodFrom);
    if (periodTo) params = params.set('period_to', periodTo);
    return this.http.get<TrialBalanceResponse>('/api/tally/trial-balance', { params });
  }

  getMasters(): Observable<TallyMastersResponse> {
    return this.http.get<TallyMastersResponse>('/api/tally/masters');
  }

  getCompanyProfile(): Observable<CompanyProfile> {
    return this.http.get<CompanyProfile>('/api/settings/company');
  }

  saveCompanyProfile(payload: CompanyProfileUpdate): Observable<CompanyProfile> {
    return this.http.put<CompanyProfile>('/api/settings/company', payload);
  }
}
