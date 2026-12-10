import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { MasterGroup, SyncedCompany, TallyUnit } from '../../core/models/tally-data.model';

@Component({
  selector: 'app-masters-tab',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="masters-grid">
      <section class="panel" aria-labelledby="companies-title">
        <header class="panel-header">
          <h2 class="panel-title" id="companies-title">Companies ({{ companies().length }})</h2>
        </header>
        <div class="panel-content">
          @for (company of companies(); track company.external_id) {
            <div class="company-card">
              <strong>{{ company.name }}</strong>
              <dl>
                <div><dt>State</dt><dd>{{ company.state || '—' }}</dd></div>
                <div><dt>Country</dt><dd>{{ company.country || '—' }}</dd></div>
                <div><dt>GSTIN</dt><dd class="mono">{{ company.gstin || '—' }}</dd></div>
                <div><dt>PAN</dt><dd class="mono">{{ company.pan || '—' }}</dd></div>
                <div><dt>Books from</dt><dd class="mono">{{ company.books_from || '—' }}</dd></div>
              </dl>
            </div>
          } @empty {
            <p class="empty-copy">No companies synced.</p>
          }
        </div>
      </section>

      <section class="panel" aria-labelledby="units-title">
        <header class="panel-header">
          <h2 class="panel-title" id="units-title">
            Units ({{ units().length }}) &amp; Godowns ({{ godowns().length }})
          </h2>
        </header>
        <div class="panel-content">
          @if (units().length > 0) {
            <h3 class="sub-heading">Units</h3>
            <ul class="chip-list">
              @for (u of units(); track u.external_id) {
                <li>{{ u.symbol || u.name }}</li>
              }
            </ul>
          }
          @if (godowns().length > 0) {
            <h3 class="sub-heading">Godowns</h3>
            <ul class="chip-list">
              @for (g of godowns(); track g.external_id) {
                <li>{{ g.name }}</li>
              }
            </ul>
          }
          @if (units().length === 0 && godowns().length === 0) {
            <p class="empty-copy">No units or godowns synced.</p>
          }
        </div>
      </section>

      <section class="panel" aria-labelledby="lg-title">
        <header class="panel-header">
          <h2 class="panel-title" id="lg-title">
            Ledger groups ({{ ledgerGroups().length }})
          </h2>
        </header>
        <div class="table-scroll master-table-wrap" tabindex="0" role="region" aria-labelledby="lg-title">
          <table class="data-table">
            <thead>
              <tr><th>Name</th><th>Parent</th></tr>
            </thead>
            <tbody>
              @for (g of ledgerGroups(); track g.external_id) {
                <tr><td><strong>{{ g.name }}</strong></td><td>{{ g.parent_name || '—' }}</td></tr>
              } @empty {
                <tr><td colspan="2" class="empty-table-state">No ledger groups synced.</td></tr>
              }
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel" aria-labelledby="sg-title">
        <header class="panel-header">
          <h2 class="panel-title" id="sg-title">Stock groups ({{ stockGroups().length }})</h2>
        </header>
        <div class="table-scroll master-table-wrap" tabindex="0" role="region" aria-labelledby="sg-title">
          <table class="data-table">
            <thead>
              <tr><th>Name</th><th>Parent</th></tr>
            </thead>
            <tbody>
              @for (g of stockGroups(); track g.external_id) {
                <tr><td><strong>{{ g.name }}</strong></td><td>{{ g.parent_name || '—' }}</td></tr>
              } @empty {
                <tr><td colspan="2" class="empty-table-state">No stock groups synced.</td></tr>
              }
            </tbody>
          </table>
        </div>
      </section>
    </div>
  `,
  styles: `
    .masters-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }

    .company-card {
      display: grid;
      gap: 10px;
      padding: 12px;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #fdfbf7;
    }

    .company-card + .company-card {
      margin-top: 10px;
    }

    .company-card strong {
      color: var(--text);
      font-size: 0.92rem;
    }

    .company-card dl {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px 14px;
      margin: 0;
    }

    .company-card dt {
      color: var(--muted);
      font-size: 0.64rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }

    .company-card dd {
      margin: 2px 0 0;
      color: var(--text);
      font-size: 0.76rem;
      font-weight: 600;
    }

    .sub-heading {
      margin: 12px 0 6px;
      color: var(--text-secondary);
      font-size: 0.74rem;
      font-weight: 700;
    }

    .sub-heading:first-child {
      margin-top: 0;
    }

    .chip-list {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin: 0;
      padding: 0;
      list-style: none;
    }

    .chip-list li {
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 3px 10px;
      background: var(--surface-subtle);
      color: var(--text);
      font-size: 0.72rem;
      font-weight: 550;
    }

    .master-table-wrap {
      max-height: 360px;
    }

    .master-table-wrap .data-table {
      min-width: 0;
    }

    .empty-copy {
      margin: 0;
      color: var(--muted);
      font-size: 0.76rem;
    }

    @media (max-width: 1100px) {
      .masters-grid {
        grid-template-columns: minmax(0, 1fr);
      }
    }
  `,
})
export class MastersTab {
  readonly companies = input.required<SyncedCompany[]>();
  readonly units = input.required<TallyUnit[]>();
  readonly godowns = input.required<MasterGroup[]>();
  readonly ledgerGroups = input.required<MasterGroup[]>();
  readonly stockGroups = input.required<MasterGroup[]>();
}
