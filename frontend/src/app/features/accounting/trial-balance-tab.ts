import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrialBalanceLine, TrialBalancePeriod } from '../../core/models/tally-data.model';
import { formatSignedBalance } from '../../core/utils/voucher-utils';

@Component({
  selector: 'app-trial-balance-tab',
  standalone: true,
  imports: [CommonModule, FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-labelledby="tb-title">
      <header class="panel-header-split">
        <div>
          <h2 class="panel-title" id="tb-title">Trial balance</h2>
          <p class="panel-subtitle">
            {{ filteredLines().length }} ledger line(s). Positive balances are Dr; negative balances
            are Cr.
          </p>
        </div>
        <div class="tab-panel-controls">
          @if (periods().length > 1) {
            <label class="inline-select">
              <span>Period</span>
              <select [ngModel]="periodKey()" (ngModelChange)="periodChanged.emit($event)">
                @for (p of periods(); track p.period_from + p.period_to) {
                  <option [value]="p.period_from + '|' + p.period_to">
                    {{ p.period_from }} → {{ p.period_to }}
                  </option>
                }
              </select>
            </label>
          }
          <input
            type="search"
            aria-label="Search trial balance"
            placeholder="Search ledger or group"
            [ngModel]="search()"
            (ngModelChange)="search.set($event); page.set(1)"
          />
        </div>
      </header>
      <div class="table-scroll" tabindex="0" role="region" aria-labelledby="tb-title">
        <table class="data-table">
          <thead>
            <tr>
              <th>Ledger</th>
              <th>Group</th>
              <th class="num">Opening</th>
              <th class="num">Debit</th>
              <th class="num">Credit</th>
              <th class="num">Closing</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            @for (line of pagedLines(); track line.external_id + line.period_from) {
              <tr>
                <td><strong>{{ line.ledger_name }}</strong></td>
                <td>{{ line.group_name || '—' }}</td>
                <td class="num mono">{{ formatSignedBalance(line.opening_balance) }}</td>
                <td class="num mono">₹{{ line.debit | number: '1.2-2' }}</td>
                <td class="num mono">₹{{ line.credit | number: '1.2-2' }}</td>
                <td class="num mono amount-cell">{{ formatSignedBalance(line.closing_balance) }}</td>
                <td><span class="source-badge">{{ line.source }}</span></td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty-table-state">No trial balance lines match.</td>
              </tr>
            }
          </tbody>
          @if (filteredLines().length > 0 && !search().trim()) {
            <tfoot>
              <tr class="totals-row">
                <td colspan="2"><strong>Total</strong></td>
                <td class="num mono">{{ formatSignedBalance(totals().opening_balance) }}</td>
                <td class="num mono">₹{{ totals().debit | number: '1.2-2' }}</td>
                <td class="num mono">₹{{ totals().credit | number: '1.2-2' }}</td>
                <td class="num mono">{{ formatSignedBalance(totals().closing_balance) }}</td>
                <td></td>
              </tr>
            </tfoot>
          }
        </table>
      </div>
      @if (filteredLines().length > pageSize()) {
        <footer class="table-footer">
          <span>
            Showing <strong>{{ (safePage() - 1) * pageSize() + 1 }}</strong
            >–<strong>{{
              safePage() * pageSize() > filteredLines().length
                ? filteredLines().length
                : safePage() * pageSize()
            }}</strong>
            of <strong>{{ filteredLines().length }}</strong> lines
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

    .inline-select {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      color: var(--muted);
      font-size: 0.72rem;
    }

    .source-badge {
      display: inline-flex;
      align-items: center;
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 2px 8px;
      background: var(--surface-subtle);
      color: var(--text-secondary);
      font-size: 0.64rem;
      font-weight: 650;
    }

    .totals-row td {
      border-top: 2px solid var(--line);
      border-bottom: 0;
      background: #fdfbf6;
      color: var(--text);
      font-weight: 700;
    }
  `,
})
export class TrialBalanceTab {
  readonly lines = input.required<TrialBalanceLine[]>();
  readonly periods = input.required<TrialBalancePeriod[]>();
  readonly periodKey = input.required<string>();
  readonly totals = input.required<{
    opening_balance: number;
    debit: number;
    credit: number;
    closing_balance: number;
  }>();

  readonly periodChanged = output<string>();

  readonly search = signal('');
  readonly page = signal(1);
  readonly pageSize = signal(50);

  readonly filteredLines = computed(() => {
    const q = this.search().trim().toLowerCase();
    const list = this.lines();
    if (!q) return list;
    return list.filter(
      (line) =>
        line.ledger_name.toLowerCase().includes(q) || line.group_name.toLowerCase().includes(q),
    );
  });

  readonly totalPages = computed(() =>
    Math.max(1, Math.ceil(this.filteredLines().length / this.pageSize())),
  );

  readonly safePage = computed(() => Math.min(Math.max(1, this.page()), this.totalPages()));

  readonly pagedLines = computed(() => {
    const sz = this.pageSize();
    const start = (this.safePage() - 1) * sz;
    return this.filteredLines().slice(start, start + sz);
  });

  protected readonly formatSignedBalance = formatSignedBalance;
}
