import type { VoucherItem } from '../models/tally-data.model';

export type DatePreset = 'all' | 'today' | 'yesterday' | 'week' | 'month' | 'fy' | 'custom';

export interface NormalizeDateOptions {
  fallback?: string;
  parseOtherFormats?: boolean;
}

/** Normalizes Tally date strings to a YYYY-MM-DD key. */
export function normalizeVoucherDate(
  raw?: string | Date | null,
  options: NormalizeDateOptions = {},
): string {
  const fallback = options.fallback ?? '';
  if (!raw) return fallback;

  const rawStr = String(raw).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(rawStr)) return rawStr;
  if (/^\d{8}$/.test(rawStr)) {
    return `${rawStr.slice(0, 4)}-${rawStr.slice(4, 6)}-${rawStr.slice(6, 8)}`;
  }

  if (options.parseOtherFormats) {
    const parsed = new Date(rawStr);
    if (!Number.isNaN(parsed.getTime())) return parsed.toISOString().slice(0, 10);
    return fallback;
  }

  return rawStr.slice(0, 10);
}

export interface VoucherTotalOptions {
  absItemAmounts?: boolean;
}

/** Total for a voucher: explicit total, else items, else ledger entries, else 0. */
export function getVoucherTotal(
  voucher: VoucherItem,
  options: VoucherTotalOptions = {},
): number {
  if (
    voucher.total_amount !== undefined &&
    voucher.total_amount !== null &&
    voucher.total_amount > 0
  ) {
    return voucher.total_amount;
  }

  const items = voucher.inventory_entries || [];
  if (items.length > 0) {
    return items.reduce((acc, item) => {
      const amount = Number(item.amount) || 0;
      return acc + (options.absItemAmounts ? Math.abs(amount) : amount);
    }, 0);
  }

  if (voucher.ledger_entries && voucher.ledger_entries.length > 0) {
    return voucher.ledger_entries.reduce(
      (acc, item) => acc + Math.abs(Number(item.amount) || 0),
      0,
    );
  }

  return 0;
}

/** Best available party name for a voucher. */
export function getPartyDisplayName(voucher: VoucherItem): string {
  return voucher.party?.name || voucher.party?.ledger_name || 'N/A';
}

/** Local YYYY-MM-DD date string (avoids UTC off-by-one shifts). */
function toLocalISODate(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function computeDateRange(
  preset: Exclude<DatePreset, 'custom'>,
): { from: string; to: string } {
  const today = new Date();
  if (preset === 'all') return { from: '', to: '' };
  if (preset === 'today') {
    const value = toLocalISODate(today);
    return { from: value, to: value };
  }
  if (preset === 'yesterday') {
    const yesterday = new Date(today);
    yesterday.setDate(yesterday.getDate() - 1);
    const value = toLocalISODate(yesterday);
    return { from: value, to: value };
  }
  if (preset === 'week') {
    const past = new Date(today);
    past.setDate(past.getDate() - 7);
    return { from: toLocalISODate(past), to: toLocalISODate(today) };
  }
  if (preset === 'month') {
    return {
      from: toLocalISODate(new Date(today.getFullYear(), today.getMonth(), 1)),
      to: toLocalISODate(today),
    };
  }
  const year = today.getMonth() < 3 ? today.getFullYear() - 1 : today.getFullYear();
  return { from: `${year}-04-01`, to: toLocalISODate(today) };
}

/** Format a signed balance (+Dr / -Cr) cleanly for Indian accounting tables. */
export function formatSignedBalance(amount: number): string {
  const abs = Math.abs(amount || 0).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  if (amount > 0) return `₹${abs} Dr`;
  if (amount < 0) return `₹${abs} Cr`;
  return `₹0.00`;
}
