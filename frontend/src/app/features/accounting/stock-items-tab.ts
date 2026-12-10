import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TallyStockItem } from '../../core/models/tally-data.model';

@Component({
  selector: 'app-stock-items-tab',
  standalone: true,
  imports: [CommonModule, FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-labelledby="stock-title">
      <header class="panel-header-split">
        <div>
          <h2 class="panel-title" id="stock-title">Stock items</h2>
          <p class="panel-subtitle">{{ filteredStockItems().length }} matching stock item(s).</p>
        </div>
        <div class="tab-panel-controls">
          <select
            aria-label="Filter stock items by group"
            [ngModel]="groupFilter()"
            (ngModelChange)="groupFilter.set($event); page.set(1)"
          >
            <option value="all">All stock groups</option>
            @for (grp of groups(); track grp) {
              <option [value]="grp">{{ grp }}</option>
            }
          </select>
          <input
            type="search"
            aria-label="Search stock items"
            placeholder="Search item, group, HSN, unit"
            [ngModel]="search()"
            (ngModelChange)="search.set($event); page.set(1)"
          />
        </div>
      </header>
      <div class="table-scroll" tabindex="0" role="region" aria-labelledby="stock-title">
        <table class="data-table">
          <thead>
            <tr>
              <th>Item name</th>
              <th>Stock group</th>
              <th>Unit</th>
              <th>HSN</th>
              <th class="num">Opening qty</th>
              <th class="num">Opening rate</th>
              <th class="num">Opening value</th>
            </tr>
          </thead>
          <tbody>
            @for (item of pagedStockItems(); track item.external_id) {
              <tr>
                <td><strong>{{ item.name }}</strong></td>
                <td>{{ item.parent_name || '—' }}</td>
                <td>{{ item.base_unit || '—' }}</td>
                <td class="mono">{{ item.hsn_code || '—' }}</td>
                <td class="num mono">
                  {{ item.opening_quantity_raw || item.opening_quantity }}
                </td>
                <td class="num mono">₹{{ item.opening_rate | number: '1.2-2' }}</td>
                <td class="num mono amount-cell">₹{{ item.opening_value | number: '1.2-2' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty-table-state">No stock items match these filters.</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      @if (filteredStockItems().length > pageSize()) {
        <footer class="table-footer">
          <span>
            Showing <strong>{{ (safePage() - 1) * pageSize() + 1 }}</strong
            >–<strong>{{
              safePage() * pageSize() > filteredStockItems().length
                ? filteredStockItems().length
                : safePage() * pageSize()
            }}</strong>
            of <strong>{{ filteredStockItems().length }}</strong> items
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
export class StockItemsTab {
  readonly stockItems = input.required<TallyStockItem[]>();
  readonly groups = input.required<string[]>();

  readonly search = signal('');
  readonly groupFilter = signal('all');
  readonly page = signal(1);
  readonly pageSize = signal(50);

  readonly filteredStockItems = computed(() => {
    const q = this.search().trim().toLowerCase();
    const grp = this.groupFilter();
    return this.stockItems().filter((item) => {
      if (grp !== 'all' && item.parent_name !== grp) return false;
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        item.parent_name.toLowerCase().includes(q) ||
        item.hsn_code.toLowerCase().includes(q) ||
        item.base_unit.toLowerCase().includes(q)
      );
    });
  });

  readonly totalPages = computed(() =>
    Math.max(1, Math.ceil(this.filteredStockItems().length / this.pageSize())),
  );

  readonly safePage = computed(() => Math.min(Math.max(1, this.page()), this.totalPages()));

  readonly pagedStockItems = computed(() => {
    const sz = this.pageSize();
    const start = (this.safePage() - 1) * sz;
    return this.filteredStockItems().slice(start, start + sz);
  });
}
