import { ChangeDetectionStrategy, Component, computed, input, model } from '@angular/core';
import { FormsModule } from '@angular/forms';

@Component({
  selector: 'app-table-pagination',
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (visible()) {
      <footer class="table-footer">
        <span>
          Showing <strong>{{ startIndex() }}</strong>–<strong>{{ endIndex() }}</strong>
          of <strong>{{ totalItems() }}</strong> {{ itemLabel() }}
        </span>
        <div class="pagination-controls">
          @if (pageSizeOptions().length > 0) {
            <label>
              Rows
              <select [ngModel]="pageSize()" (ngModelChange)="onPageSizeChange(+$event)">
                @for (opt of pageSizeOptions(); track opt) {
                  <option [ngValue]="opt">{{ opt }}</option>
                }
              </select>
            </label>
          }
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
  `,
})
export class TablePagination {
  readonly totalItems = input.required<number>();
  readonly page = model(1);
  readonly pageSize = model(50);
  readonly itemLabel = input('items');
  readonly pageSizeOptions = input<number[]>([]);
  readonly hideWhenSinglePage = input(true);

  readonly totalPages = computed(() =>
    Math.max(1, Math.ceil(this.totalItems() / this.pageSize())),
  );

  readonly safePage = computed(() => Math.min(Math.max(1, this.page()), this.totalPages()));

  readonly visible = computed(() =>
    this.hideWhenSinglePage()
      ? this.totalItems() > this.pageSize()
      : this.totalItems() > 0,
  );

  readonly startIndex = computed(() => (this.safePage() - 1) * this.pageSize() + 1);

  readonly endIndex = computed(() =>
    Math.min(this.safePage() * this.pageSize(), this.totalItems()),
  );

  protected onPageSizeChange(nextSize: number): void {
    this.pageSize.set(nextSize);
    this.page.set(1);
  }
}

/**
 * Slices `items` for a 1-based `page` and `pageSize`, clamping out-of-range pages.
 */
export function paginateSlice<T>(items: readonly T[], page: number, pageSize: number): T[] {
  const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const start = (safePage - 1) * pageSize;
  return items.slice(start, start + pageSize);
}
