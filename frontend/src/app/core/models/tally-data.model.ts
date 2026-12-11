export interface BatchItem {
  batch_name?: string;
  godown_name?: string;
}

export interface InventoryItem {
  item_name: string;
  billed_qty?: string;
  quantity?: number;
  rate?: number | string;
  rate_raw?: string;
  amount?: number;
  unit?: string;
  batches?: BatchItem[];
}

export interface LedgerEntryItem {
  ledger_name: string;
  amount: number;
  raw_amount?: number;
  is_deemed_positive?: boolean;
}

export interface VoucherParty {
  name?: string;
  ledger_name?: string;
  state?: string;
  place_of_supply?: string;
  gstin?: string;
}

export interface VoucherItem {
  doc_id?: string;
  external_id?: string;
  guid: string;
  voucher_number: string;
  voucher_type?: string;
  date: string;
  vehicle_number?: string;
  party?: VoucherParty;
  inventory_entries?: InventoryItem[];
  ledger_entries?: LedgerEntryItem[];
  taxes?: {
    cgst?: number;
    sgst?: number;
    igst?: number;
    round_off?: number;
    other_charges?: number;
  };
  total_amount?: number;
  item_count?: number;
  narration?: string;
  reference?: string;
}

export interface VoucherSummaryStats {
  total_amount: number;
  distinct_parties: number;
  vehicles_count: number;
}

export interface VouchersResponse {
  total: number;
  total_synced?: number;
  page?: number;
  page_size?: number;
  voucher_types: string[];
  summary?: VoucherSummaryStats;
  vouchers: VoucherItem[];
}

export interface SyncedCompany {
  external_id: string;
  name: string;
  state: string;
  country: string;
  gstin: string;
  pan: string;
  books_from: string | null;
}

export interface TallyOverviewResponse {
  counts: Record<string, number>;
  companies: SyncedCompany[];
  last_run: {
    id: number;
    status: string;
    company_name: string;
    from_date: string;
    to_date: string;
    started_at: string | null;
    finished_at: string | null;
  } | null;
}

export interface TallyLedger {
  external_id: string;
  guid: string;
  name: string;
  parent_name: string;
  opening_balance: number;
  gstin: string;
  gst_registration_type: string;
  pan: string;
  mailing_name: string;
  address: string;
  state: string;
  country: string;
  pincode: string;
  email: string;
  phone: string;
  is_active: boolean;
}

export interface LedgersResponse {
  total: number;
  groups: string[];
  ledgers: TallyLedger[];
}

export interface TallyStockItem {
  external_id: string;
  guid: string;
  name: string;
  parent_name: string;
  base_unit: string;
  hsn_code: string;
  opening_quantity: number;
  opening_quantity_raw: string;
  opening_rate: number;
  opening_value: number;
}

export interface StockItemsResponse {
  total: number;
  groups: string[];
  stock_items: TallyStockItem[];
}

export interface TrialBalanceLine {
  external_id: string;
  ledger_name: string;
  group_name: string;
  period_from: string;
  period_to: string;
  opening_balance: number;
  debit: number;
  credit: number;
  closing_balance: number;
  source: string;
}

export interface TrialBalancePeriod {
  period_from: string;
  period_to: string;
}

export interface TrialBalanceResponse {
  total: number;
  periods: TrialBalancePeriod[];
  period_from: string;
  period_to: string;
  totals: {
    opening_balance: number;
    debit: number;
    credit: number;
    closing_balance: number;
  };
  lines: TrialBalanceLine[];
}

export interface MasterGroup {
  external_id: string;
  name: string;
  parent_name: string;
}

export interface TallyUnit {
  external_id: string;
  name: string;
  symbol: string;
  is_base_unit: boolean;
}

export interface TallyMastersResponse {
  companies: SyncedCompany[];
  ledger_groups: MasterGroup[];
  stock_groups: MasterGroup[];
  units: TallyUnit[];
  godowns: MasterGroup[];
}
