import { SyncStepStatus } from '../models/sync.model';

export const STEP_LABELS: Record<string, string> = {
  connection: 'Connection & target schema',
  companies: 'Companies',
  ledger_groups: 'Ledger groups',
  ledgers: 'Ledgers',
  stock_groups: 'Stock groups',
  stock_categories: 'Stock categories',
  units: 'Units',
  stock_items: 'Stock items',
  godowns: 'Godowns',
  voucher_types: 'Voucher types',
  cost_categories: 'Cost categories',
  cost_centres: 'Cost centres',
  currencies: 'Currencies',
  vouchers: 'Vouchers (DayBook)',
  trial_balance: 'Trial balance',
};

export function stepLabel(name: string): string {
  return STEP_LABELS[name] ?? name;
}

export function stepIcon(status: SyncStepStatus): string {
  switch (status) {
    case 'succeeded':
      return 'check_circle';
    case 'running':
      return 'hourglass_top';
    case 'failed':
      return 'error';
    case 'skipped':
      return 'skip_next';
    default:
      return 'radio_button_unchecked';
  }
}

export function statusLabel(status: string): string {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

export function formatDateTime(value: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
}
