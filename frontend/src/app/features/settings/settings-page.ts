import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  HostListener,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { UnsavedChangesHost } from '../../core/guards/unsaved-changes.guard';
import { handleTablistKeydown } from '../../core/utils/tablist-utils';
import { ConnectionsTab } from './connections-tab';
import { InvoiceProfileTab } from './invoice-profile-tab';
import { LogsTab } from './logs-tab';

export type SettingsTab = 'connections' | 'invoice' | 'logs';
const TABS: readonly SettingsTab[] = ['connections', 'invoice', 'logs'];

@Component({
  selector: 'app-settings-page',
  imports: [ConnectionsTab, InvoiceProfileTab, LogsTab],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="settings-page-shell" aria-labelledby="settings-title">
      <header class="page-heading">
        <div>
          <p class="page-kicker">Operations</p>
          <h1 id="settings-title">Settings</h1>
          <p>Configure Tally Prime, inspect the local database, and manage invoice billing details.</p>
        </div>
      </header>

      <div
        class="workspace-tablist"
        role="tablist"
        aria-label="Settings sections"
        (keydown)="onTablistKeydown($event)"
      >
        <button
          id="tab-connections"
          type="button"
          role="tab"
          class="workspace-tab"
          [attr.aria-selected]="activeTab() === 'connections'"
          [tabindex]="activeTab() === 'connections' ? 0 : -1"
          (click)="setTab('connections')"
        >
          <span class="material-symbols-outlined" aria-hidden="true">cable</span>
          <span>Connections</span>
        </button>
        <button
          id="tab-invoice"
          type="button"
          role="tab"
          class="workspace-tab"
          [attr.aria-selected]="activeTab() === 'invoice'"
          [tabindex]="activeTab() === 'invoice' ? 0 : -1"
          (click)="setTab('invoice')"
        >
          <span class="material-symbols-outlined" aria-hidden="true">description</span>
          <span>Invoice profile</span>
        </button>
        <button
          id="tab-logs"
          type="button"
          role="tab"
          class="workspace-tab"
          [attr.aria-selected]="activeTab() === 'logs'"
          [tabindex]="activeTab() === 'logs' ? 0 : -1"
          (click)="setTab('logs')"
        >
          <span class="material-symbols-outlined" aria-hidden="true">terminal</span>
          <span>Logs</span>
        </button>
      </div>

      <div role="tabpanel" [attr.aria-labelledby]="'tab-' + activeTab()">
        @if (activeTab() === 'connections') {
          <app-connections-tab />
        } @else if (activeTab() === 'invoice') {
          @defer (when activeTab() === 'invoice') {
            <app-invoice-profile-tab />
          }
        } @else {
          @defer (when activeTab() === 'logs') {
            <app-logs-tab />
          }
        }
      </div>
    </section>
  `,
  styles: `
    :host {
      display: block;
      min-width: 0;
    }

    .settings-page-shell {
      display: grid;
      width: 100%;
      max-width: 68rem;
      gap: 18px;
    }
  `,
})
export class SettingsPage implements UnsavedChangesHost {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  readonly activeTab = signal<SettingsTab>('connections');

  private readonly connectionsTab = viewChild(ConnectionsTab);
  private readonly invoiceProfileTab = viewChild(InvoiceProfileTab);

  constructor() {
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      const tab = params.get('tab') as SettingsTab | null;
      if (tab && TABS.includes(tab)) {
        this.activeTab.set(tab);
      }
    });
  }

  setTab(tab: SettingsTab): void {
    if (tab === this.activeTab()) return;
    if (
      this.hasUnsavedChanges() &&
      !window.confirm('Your settings have unsaved changes.\nSwitch tabs and discard them?')
    ) {
      return;
    }
    this.activeTab.set(tab);
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { tab },
      queryParamsHandling: 'merge',
      replaceUrl: true,
    });
  }

  onTablistKeydown(event: KeyboardEvent): void {
    handleTablistKeydown(event, TABS, this.activeTab(), (tab) => this.setTab(tab));
  }

  hasUnsavedChanges(): boolean {
    return (
      Boolean(this.connectionsTab()?.hasUnsavedChanges()) ||
      Boolean(this.invoiceProfileTab()?.hasUnsavedChanges())
    );
  }

  @HostListener('window:beforeunload', ['$event'])
  guardUnsavedOnUnload(event: BeforeUnloadEvent): void {
    if (!this.hasUnsavedChanges()) return;
    event.preventDefault();
    event.returnValue = '';
  }
}
