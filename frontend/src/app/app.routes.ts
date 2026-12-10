import { inject } from '@angular/core';
import { RedirectFunction, Router, Routes } from '@angular/router';
import { unsavedChangesGuard } from './core/guards/unsaved-changes.guard';

const redirectWithTab = (path: string, tab: string): RedirectFunction => {
  return () => inject(Router).createUrlTree([path], { queryParams: { tab } });
};

export const appRoutes: Routes = [
  { path: '', redirectTo: '/vouchers', pathMatch: 'full' },
  {
    path: 'vouchers',
    loadComponent: () =>
      import('./features/vouchers/vouchers-page').then((m) => m.VouchersPage),
    title: 'Vouchers & invoices · Langhar',
  },
  {
    path: 'data',
    loadComponent: () =>
      import('./features/accounting/accounting-page').then((m) => m.AccountingPage),
    title: 'Accounting & masters · Langhar',
  },
  {
    path: 'sync',
    loadComponent: () => import('./features/sync/sync-page').then((m) => m.SyncPage),
    title: 'Sync & backup · Langhar',
  },
  {
    path: 'settings',
    loadComponent: () =>
      import('./features/settings/settings-page').then((m) => m.SettingsPage),
    canDeactivate: [unsavedChangesGuard],
    title: 'Settings · Langhar',
  },
  // Legacy route redirects preserving deep-link tab context
  { path: 'setup', redirectTo: redirectWithTab('/settings', 'connections'), pathMatch: 'full' },
  { path: 'tally', redirectTo: redirectWithTab('/settings', 'connections'), pathMatch: 'full' },
  {
    path: 'invoice-settings',
    redirectTo: redirectWithTab('/settings', 'invoice'),
    pathMatch: 'full',
  },
  { path: 'history', redirectTo: redirectWithTab('/sync', 'history'), pathMatch: 'full' },
  { path: '**', redirectTo: '/vouchers' },
];
