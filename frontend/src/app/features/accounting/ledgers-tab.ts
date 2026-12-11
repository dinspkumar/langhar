import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TallyLedger } from '../../core/models/tally-data.model';
import { formatSignedBalance } from '../../core/utils/voucher-utils';
import { TablePagination } from '../../shared/components/table-pagination/table-pagination';

@Component({
  selector: 'app-ledgers-tab',
  standalone: true,
  imports: [FormsModule, TablePagination],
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
      <app-table-pagination
        [totalItems]="filteredLedgers().length"
        [(page)]="page"
        [(pageSize)]="pageSize"
        itemLabel="ledgers"
      />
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
