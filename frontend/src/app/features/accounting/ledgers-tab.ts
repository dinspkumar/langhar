import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TallyLedger } from '../../core/models/tally-data.model';
import { formatSignedBalance } from '../../core/utils/voucher-utils';

@Component({
  selector: 'app-ledgers-tab',
  standalone: true,
  imports: [CommonModule, FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-labelledby="ledgers-title">
      <header class="panel-header-split">
        <div>
          <h2 class="panel-title" id="ledgers-title">Ledgers</h2>
          <p class="panel-subtitle">{{ filteredLedgers().length }} matching ledger(s).</p>
        </div>
        <div class="tab-panel-controls">
          <select
            aria-label="Filter ledgers by group"
            [ngModel]="groupFilter()"
            (ngModelChange)="groupFilter.set($event); page.set(1)"
          >
            <option value="all">All groups</option>
            @for (grp of groups(); track grp) {
              <option [value]="grp">{{ grp }}</option>
            }
          </select>
          <input
            type="search"
            aria-label="Search ledgers"
            placeholder="Search name, group, GSTIN, state"
            [ngModel]="search()"
            (ngModelChange)="search.set($event); page.set(1)"
          />
        </div>
      </header>
      <div class="table-scroll" tabindex="0" role="region" aria-labelledby="ledgers-title">
        <table class="data-table">
          <thead>
            <tr>
              <th>Ledger name</th>
              <th>Group</th>
              <th class="num">Opening balance</th>
              <th>GSTIN</th>
              <th>State</th>
              <th>Contact</th>
            </tr>
          </thead>
          <tbody>
            @for (ledger of pagedLedgers(); track ledger.external_id) {
              <tr>
                <td>
                  <strong>{{ ledger.name }}</strong>
                  @if (ledger.mailing_name && ledger.mailing_name !== ledger.name) {
                    <small>{{ ledger.mailing_name }}</small>
                  }
                </td>
                <td>{{ ledger.parent_name || '—' }}</td>
                <td class="num mono amount-cell">
                  {{ formatSignedBalance(ledger.opening_balance) }}
                </td>
                <td class="mono">
                  {{ ledger.gstin || '—' }}
                  @if (ledger.gst_registration_type) {
                    <small>{{ ledger.gst_registration_type }}</small>
                  }
                </td>
                <td>{{ ledger.state || '—' }}</td>
                <td>
                  @if (ledger.phone || ledger.email) {
                    <span>{{ ledger.phone || ledger.email }}</span>
                    @if (ledger.phone && ledger.email) {
                      <small>{{ ledger.email }}</small>
                    }
                  } @else {
                    —
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty-table-state">No ledgers match these filters.</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      @if (filteredLedgers().length > pageSize()) {
        <footer class="table-footer">
          <span>
            Showing <strong>{{ (safePage() - 1) * pageSize() + 1 }}</strong
            >–<strong>{{
              safePage() * pageSize() > filteredLedgers().length
                ? filteredLedgers().length
                : safePage() * pageSize()
            }}</strong>
            of <strong>{{ filteredLedgers().length }}</strong> ledgers
          </span>
          <div class="pagination-controls">
            <button
              class="button button-small button-quiet"
              type="button"
              (click)="page.set(safePage() - 1)"
              [disabled]="safePage() <= 1"
            >
              <span class="material-symbols-outlined" aria-hidden="true">chevron_left</span>Previous
            </button>
            <span class="page-count">{{ safePage() }} / {{ totalPages() }}</span>
            <button
              class="button button-small button-quiet"
              type="button"
              (click)="page.set(safePage() + 1)"
              [disabled]="safePage() >= totalPages()"
            >
              Next<span class="material-symbols-outlined" aria-hidden="true">chevron_right</span>
            </button>
          </div>
        </footer>
      }
    </section>
  `,
  styles: `
    .tab-panel-controls {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }

    .tab-panel-controls input {
      min-width: 220px;
    }
  `,
})
export class LedgersTab {
  readonly ledgers = input.required<TallyLedger[]>();
  readonly groups = input.required<string[]>();

  readonly search = signal('');
  readonly groupFilter = signal('all');
  readonly page = signal(1);
  readonly pageSize = signal(50);

  readonly filteredLedgers = computed(() => {
    const q = this.search().trim().toLowerCase();
    const grp = this.groupFilter();
    return this.ledgers().filter((item) => {
      if (grp !== 'all' && item.parent_name !== grp) return false;
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        item.parent_name.toLowerCase().includes(q) ||
        item.gstin.toLowerCase().includes(q) ||
        item.state.toLowerCase().includes(q)
      );
    });
  });

  readonly totalPages = computed(() =>
    Math.max(1, Math.ceil(this.filteredLedgers().length / this.pageSize())),
  );

  readonly safePage = computed(() => Math.min(Math.max(1, this.page()), this.totalPages()));

  readonly pagedLedgers = computed(() => {
    const sz = this.pageSize();
    const start = (this.safePage() - 1) * sz;
    return this.filteredLedgers().slice(start, start + sz);
  });

  protected readonly formatSignedBalance = formatSignedBalance;
}
