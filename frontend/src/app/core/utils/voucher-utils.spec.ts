import { describe, expect, it } from 'vitest';
import type { VoucherItem } from '../models/tally-data.model';
import {
  computeDateRange,
  formatSignedBalance,
  getPartyDisplayName,
  getVoucherTotal,
  normalizeVoucherDate,
} from './voucher-utils';

function voucher(overrides: Partial<VoucherItem> = {}): VoucherItem {
  return {
    guid: 'guid-1',
    voucher_number: 'V-1',
    date: '2026-01-01',
    ...overrides,
  };
}

describe('normalizeVoucherDate', () => {
  it('passes through an ISO date unchanged', () => {
    expect(normalizeVoucherDate('2026-04-01')).toBe('2026-04-01');
  });

  it('converts a compact YYYYMMDD date', () => {
    expect(normalizeVoucherDate('20260401')).toBe('2026-04-01');
  });

  it('returns the fallback for empty input', () => {
    expect(normalizeVoucherDate('')).toBe('');
    expect(normalizeVoucherDate(null)).toBe('');
    expect(normalizeVoucherDate(undefined, { fallback: '2026-01-01' })).toBe('2026-01-01');
  });
});

describe('getVoucherTotal', () => {
  it('prefers an explicit positive total_amount', () => {
    const item = voucher({
      total_amount: 500,
      inventory_entries: [{ item_name: 'Widget', amount: 999 }],
    });
    expect(getVoucherTotal(item)).toBe(500);
  });

  it('falls back to summing inventory entries', () => {
    const item = voucher({
      inventory_entries: [
        { item_name: 'Widget', amount: 100 },
        { item_name: 'Gadget', amount: 250.5 },
      ],
    });
    expect(getVoucherTotal(item)).toBe(350.5);
  });

  it('optionally takes absolute inventory amounts', () => {
    const item = voucher({
      inventory_entries: [{ item_name: 'Return', amount: -100 }],
    });
    expect(getVoucherTotal(item)).toBe(-100);
    expect(getVoucherTotal(item, { absItemAmounts: true })).toBe(100);
  });

  it('falls back to absolute ledger entries, then zero', () => {
    const item = voucher({
      ledger_entries: [
        { ledger_name: 'Sales', amount: -200 },
        { ledger_name: 'Tax', amount: 50 },
      ],
    });
    expect(getVoucherTotal(item)).toBe(250);
    expect(getVoucherTotal(voucher())).toBe(0);
  });
});

describe('getPartyDisplayName', () => {
  it('prefers party name, then ledger_name, then N/A', () => {
    expect(getPartyDisplayName(voucher({ party: { name: 'Acme', ledger_name: 'Acme Ledger' } }))).toBe(
      'Acme',
    );
    expect(getPartyDisplayName(voucher({ party: { ledger_name: 'Acme Ledger' } }))).toBe(
      'Acme Ledger',
    );
    expect(getPartyDisplayName(voucher())).toBe('N/A');
  });
});

describe('formatSignedBalance', () => {
  it('formats debit, credit and zero balances', () => {
    expect(formatSignedBalance(1000)).toBe('₹1,000.00 Dr');
    expect(formatSignedBalance(-1000)).toBe('₹1,000.00 Cr');
    expect(formatSignedBalance(0)).toBe('₹0.00');
  });
});

describe('computeDateRange', () => {
  it('returns an open range for "all"', () => {
    expect(computeDateRange('all')).toEqual({ from: '', to: '' });
  });

  it('returns a single-day range for "today"', () => {
    const { from, to } = computeDateRange('today');
    expect(from).toBe(to);
    expect(from).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('returns a bounded range for "fy" starting 1 April', () => {
    const { from, to } = computeDateRange('fy');
    expect(from).toMatch(/^\d{4}-04-01$/);
    expect(to >= from).toBe(true);
  });
});
