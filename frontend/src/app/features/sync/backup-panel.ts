import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, computed, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ExportImportService } from '../../core/services/export-import.service';
import { SyncService } from '../../core/services/sync.service';
import { extractApiErrorMessage } from '../../core/utils/api-error';

async function transferErrorMessage(err: HttpErrorResponse, fallback: string): Promise<string> {
  const body: unknown = err?.error;
  if (typeof Blob !== 'undefined' && body instanceof Blob) {
    try {
      const text = await body.text();
      if (text) {
        try {
          const parsed: unknown = JSON.parse(text);
          if (parsed && typeof parsed === 'object') {
            const detail = (parsed as { detail?: unknown }).detail;
            if (typeof detail === 'string' && detail.trim()) return detail;
            if (Array.isArray(detail) && detail.length > 0) {
              const first = detail[0] as { msg?: unknown };
              if (first?.msg) return String(first.msg).replace(/^Value error,\s*/i, '');
            }
          }
        } catch {
          // Not JSON — fall through to the generic message below.
        }
      }
    } catch {
      // Reading the blob failed — fall through to the generic message below.
    }
  }
  return extractApiErrorMessage(err, fallback);
}

function generatedExportFilename(now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  const date = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
  const time = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  return `langhar-export-${date}-${time}.json`;
}

function filenameFromContentDisposition(header: string | null): string | null {
  if (!header) return null;
  const match = header.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  if (!match?.[1]) return null;
  let filename = match[1].trim();
  try {
    filename = decodeURIComponent(filename);
  } catch {
    // Keep raw value when not valid percent-encoding.
  }
  filename = filename.split(/[\\/]/).pop()?.trim() ?? '';
  if (!/^[A-Za-z0-9._\- ]+\.json$/i.test(filename)) return null;
  return filename;
}

@Component({
  selector: 'app-backup-panel',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="backup-stack">
      @if (error(); as err) {
        <div class="alert-banner alert-error" role="alert">
          <span class="material-symbols-outlined" aria-hidden="true">error</span>
          <div class="alert-content">{{ err }}</div>
          <button
            class="alert-close"
            type="button"
            (click)="error.set(null)"
            aria-label="Dismiss"
          >
            <span class="material-symbols-outlined" aria-hidden="true">close</span>
          </button>
        </div>
      }

      @if (success(); as ok) {
        <div class="alert-banner alert-success" role="status">
          <span class="material-symbols-outlined" aria-hidden="true">check_circle</span>
          <div class="alert-content">{{ ok }}</div>
          <button
            class="alert-close"
            type="button"
            (click)="success.set(null)"
            aria-label="Dismiss"
          >
            <span class="material-symbols-outlined" aria-hidden="true">close</span>
          </button>
        </div>
      }

      <div class="backup-grid">
        <section class="panel" aria-labelledby="backup-export-title">
          <header class="panel-header">
            <h2 class="panel-title" id="backup-export-title">Export snapshot</h2>
            <p class="panel-subtitle">
              Download all synced collections from the local SQLite database as a portable
              <code>langhar-portable-export</code> v1 JSON file.
            </p>
          </header>
          <div class="panel-content">
            <p class="panel-subtitle">
              Vouchers exported: {{ fromDate() || 'beginning' }} to {{ toDate() || 'latest' }}
              (dates selected on the Run tab). Masters are always included.
            </p>
            <button type="button" [disabled]="busy()" (click)="exportToFile()">
              @if (exporting()) {
                <span class="spinner spinner-light" aria-hidden="true"></span> Exporting…
              } @else {
                <span class="material-symbols-outlined" aria-hidden="true">download</span>
                Export to JSON file
              }
            </button>
          </div>
        </section>

        <section class="panel" aria-labelledby="backup-import-title">
          <header class="panel-header">
            <h2 class="panel-title" id="backup-import-title">Import snapshot</h2>
            <p class="panel-subtitle">
              Restore or migrate data from a previously exported JSON file. Records are upserted
              idempotently by external ID.
            </p>
          </header>
          <div class="panel-content">
            <button
              type="button"
              class="button-quiet"
              [disabled]="busy()"
              (click)="importFileInput.click()"
            >
              @if (importing()) {
                <span class="spinner" aria-hidden="true"></span> Importing…
              } @else {
                <span class="material-symbols-outlined" aria-hidden="true">upload</span>
                Choose JSON file…
              }
            </button>
            <input
              #importFileInput
              type="file"
              hidden
              accept=".json,application/json"
              (change)="onImportFileSelected($event)"
            />
          </div>
        </section>
      </div>

      <section class="panel" aria-labelledby="backup-clear-title">
        <header class="panel-header">
          <h2 class="panel-title" id="backup-clear-title">Clear synced data</h2>
          <p class="panel-subtitle">
            Permanently delete all synced companies, ledgers, masters, vouchers, and trial balance
            records from the local SQLite database (<code>langhar.db</code>). Your Tally Prime data
            and local connection settings are not affected.
          </p>
        </header>
        <div class="panel-content clear-actions">
          @if (!confirmingClear()) {
            <button
              type="button"
              class="button-danger"
              [disabled]="busy()"
              (click)="requestClear()"
            >
              @if (clearing()) {
                <span class="spinner spinner-light" aria-hidden="true"></span> Clearing…
              } @else {
                <span class="material-symbols-outlined" aria-hidden="true">delete_sweep</span>
                Clear synced data
              }
            </button>
          } @else {
            <span class="clear-confirm-text">Delete all synced records from langhar.db?</span>
            <button
              type="button"
              class="button-danger"
              [disabled]="busy()"
              (click)="confirmClear()"
            >
              @if (clearing()) {
                <span class="spinner spinner-light" aria-hidden="true"></span> Clearing…
              } @else {
                Confirm clear
              }
            </button>
            <button
              type="button"
              class="button-quiet"
              [disabled]="clearing()"
              (click)="cancelClear()"
            >
              Cancel
            </button>
          }
        </div>
      </section>
    </div>
  `,
  styles: `
    .backup-stack {
      display: grid;
      gap: 16px;
      max-width: 68rem;
    }

    .backup-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }

    @media (max-width: 760px) {
      .backup-grid {
        grid-template-columns: minmax(0, 1fr);
      }
    }

    .clear-actions {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }

    .clear-confirm-text {
      font-weight: 600;
      color: var(--red-text);
    }
  `,
})
export class BackupPanel {
  private readonly exportImportService = inject(ExportImportService);
  private readonly syncService = inject(SyncService);
  private readonly destroyRef = inject(DestroyRef);

  readonly fromDate = input<string>('');
  readonly toDate = input<string>('');
  readonly exporting = signal(false);
  readonly importing = signal(false);
  readonly clearing = signal(false);
  readonly confirmingClear = signal(false);
  readonly busy = computed(() => this.exporting() || this.importing() || this.clearing());
  readonly error = signal<string | null>(null);
  readonly success = signal<string | null>(null);

  exportToFile(): void {
    if (this.busy()) return;
    this.error.set(null);
    this.success.set(null);
    this.exporting.set(true);
    this.exportImportService
      .download(this.fromDate(), this.toDate())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (response) => {
          const filename =
            filenameFromContentDisposition(response.headers.get('Content-Disposition')) ??
            generatedExportFilename();
          try {
            this.saveBlob(response.body ?? new Blob([], { type: 'application/json' }), filename);
            this.success.set(`Export saved as ${filename}.`);
          } catch {
            this.error.set('Could not export the data. Please try again.');
          } finally {
            this.exporting.set(false);
          }
        },
        error: (err: HttpErrorResponse) => {
          void transferErrorMessage(err, 'Could not export the data. Please try again.').then(
            (message) => {
              this.exporting.set(false);
              this.error.set(message);
            },
          );
        },
      });
  }

  onImportFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    input.value = '';
    if (!file || this.busy()) return;
    this.error.set(null);
    this.success.set(null);
    this.importing.set(true);
    this.exportImportService
      .importFile(file)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          this.importing.set(false);
          this.success.set(this.importSummary(result.imported));
        },
        error: (err: HttpErrorResponse) => {
          this.importing.set(false);
          this.error.set(extractApiErrorMessage(err, 'Could not import the file. Please try again.'));
        },
      });
  }

  requestClear(): void {
    if (this.busy()) return;
    this.error.set(null);
    this.success.set(null);
    this.confirmingClear.set(true);
  }

  cancelClear(): void {
    this.confirmingClear.set(false);
  }

  confirmClear(): void {
    if (this.busy()) return;
    this.error.set(null);
    this.success.set(null);
    this.clearing.set(true);
    this.syncService
      .clearSyncedData()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          this.clearing.set(false);
          this.confirmingClear.set(false);
          this.success.set(
            `Cleared ${result.deleted_total} record${result.deleted_total === 1 ? '' : 's'} from local database.`,
          );
        },
        error: (err: HttpErrorResponse) => {
          this.clearing.set(false);
          this.confirmingClear.set(false);
          this.error.set(
            extractApiErrorMessage(err, 'Could not clear synced data. Please try again.'),
          );
        },
      });
  }

  private importSummary(imported: Record<string, number> | null | undefined): string {
    const entries = Object.entries(imported ?? {});
    if (entries.length === 0) return 'Import completed.';
    const counts = entries.map(([table, count]) => `${table} ${count}`).join(', ');
    return `Imported: ${counts}.`;
  }

  private saveBlob(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    anchor.style.display = 'none';
    document.body.appendChild(anchor);
    try {
      anchor.click();
    } finally {
      anchor.remove();
      URL.revokeObjectURL(url);
    }
  }
}
