import type { SaleItem, SaleRecord } from '../models/bill.model';
import type { BatchItem, InventoryItem, VoucherItem } from '../models/tally-data.model';
import {
  getPartyDisplayName,
  getVoucherTotal,
  normalizeVoucherDate as normalizeDate,
} from '../utils/voucher-utils';

export const parseCleanQuantity = (
  rawVal?: number | string,
  billedQtyStr?: string,
  batches?: BatchItem[],
  amount?: number,
  rate?: number,
): { quantity: number; unit?: string } => {
  const candidates = [billedQtyStr, typeof rawVal === 'string' ? rawVal : ''];

  for (const str of candidates) {
    if (!str || typeof str !== 'string') continue;
    let s = str.trim();
    if (!s) continue;

    s = s.replace(/,/g, '').replace(/^=+\s*/, '');

    const rawSegments = s
      .split('=')
      .map((seg) => seg.trim())
      .filter((seg) => /\d/.test(seg));
    if (rawSegments.length > 0) {
      const parsedSegments: Array<{ quantity: number; unit?: string; raw: string }> = [];
      for (const seg of rawSegments) {
        const match = seg.match(/[-+]?\d*\.?\d+/);
        if (!match) continue;
        const parsed = Math.abs(parseFloat(match[0]));
        if (Number.isNaN(parsed) || parsed <= 0) continue;
        const rest = seg.replace(match[0], '').trim();
        const unitMatch = rest.match(/[a-zA-Z]+/);
        const unit = unitMatch ? unitMatch[0] : undefined;
        parsedSegments.push({ quantity: parsed, unit, raw: seg });
      }

      if (parsedSegments.length > 0) {
        const isBag = (u?: string) => !!u && /^(bag|bags|bgs|bg)$/i.test(u);
        const bagSegment = parsedSegments.find((p) => isBag(p.unit));
        if (bagSegment) {
          return { quantity: bagSegment.quantity, unit: bagSegment.unit };
        }

        const isWeight = (u?: string) =>
          !!u && /^(qtl|qntl|quintal|quintals|kg|kgs|mt|ton|tons|tonne|tonnes)$/i.test(u);
        const nonWeight = parsedSegments.find((p) => p.unit && !isWeight(p.unit));
        if (nonWeight && parsedSegments.some((p) => isWeight(p.unit))) {
          return { quantity: nonWeight.quantity, unit: nonWeight.unit };
        }

        return { quantity: parsedSegments[0].quantity, unit: parsedSegments[0].unit };
      }
    }
  }

  if (typeof rawVal === 'number' && !Number.isNaN(rawVal) && Math.abs(rawVal) > 0) {
    return { quantity: Math.abs(rawVal) };
  }

  if (batches && batches.length > 0) {
    // Firestore batch items only carry batch_name/godown_name; keep safe fallback.
    void batches;
  }

  if (amount && rate && Math.abs(rate) > 0) {
    const computed = Math.round((Math.abs(amount) / Math.abs(rate)) * 100) / 100;
    if (computed > 0) {
      return { quantity: computed };
    }
  }

  return { quantity: 1 };
};

export const parseCleanRate = (
  rateVal?: number | string,
  rateRaw?: string,
  amount?: number,
  quantity?: number,
): number => {
  const candidates = [rateRaw, typeof rateVal === 'string' ? rateVal : ''];
  for (const str of candidates) {
    if (!str || typeof str !== 'string') continue;
    const part = str.replace(/,/g, '').split('/')[0].trim();
    const match = part.match(/[-+]?\d*\.?\d+/);
    if (match) {
      const parsed = Math.abs(parseFloat(match[0]));
      if (!Number.isNaN(parsed) && parsed > 0) return parsed;
    }
  }

  if (typeof rateVal === 'number' && !Number.isNaN(rateVal) && rateVal > 0) {
    return Math.abs(rateVal);
  }

  if (amount && quantity && quantity > 0) {
    return Math.round((Math.abs(amount) / quantity) * 100) / 100;
  }

  return 0;
};

export const normalizeVoucherDate = (raw?: string | Date): string =>
  normalizeDate(raw, {
    fallback: new Date().toISOString().slice(0, 10),
    parseOtherFormats: true,
  });

const VEHICLE_NUMBER_PLACEHOLDERS = new Set([
  '—',
  '-',
  'N/A',
  'NA',
  'NIL',
  'NONE',
  'NULL',
]);

export const normalizeVehicleNumber = (value?: string | null): string | undefined => {
  const trimmed = String(value ?? '').trim();
  if (!trimmed || VEHICLE_NUMBER_PLACEHOLDERS.has(trimmed.toUpperCase())) return undefined;
  return trimmed;
};

export const mapVoucherToSaleRecord = (v: VoucherItem): SaleRecord => {
  const dateISO = normalizeVoucherDate(v.date);

  const rawItems = v.inventory_entries || [];
  const items: SaleItem[] = rawItems.map((item: InventoryItem) => {
    const amount = Math.abs(Number(item.amount) || 0);
    const qtyInfo = parseCleanQuantity(
      item.quantity,
      item.billed_qty,
      item.batches,
      amount,
      typeof item.rate === 'number' ? item.rate : undefined,
    );
    const rate = parseCleanRate(item.rate, item.rate_raw, amount, qtyInfo.quantity);
    return {
      name: item.item_name || 'Item',
      quantity: qtyInfo.quantity,
      rate,
      amount,
      unit: qtyInfo.unit || item.unit,
      billed_qty: item.billed_qty,
    };
  });

  const totalAmount = getVoucherTotal(v, { absItemAmounts: true });
  const totalGst =
    (v.taxes?.cgst || 0) + (v.taxes?.sgst || 0) + (v.taxes?.igst || 0) || undefined;

  return {
    voucherNumber: v.voucher_number || 'N/A',
    voucherType: v.voucher_type,
    dateISO,
    partyName: getPartyDisplayName(v),
    partyState: v.party?.state || undefined,
    partyGstin: v.party?.gstin || undefined,
    narration: v.narration || undefined,
    truckNumber: normalizeVehicleNumber(v.vehicle_number),
    items,
    totalAmount,
    totalGst,
    reference: v.reference || undefined,
    invoiceNumber: v.voucher_number || undefined,
  };
};
