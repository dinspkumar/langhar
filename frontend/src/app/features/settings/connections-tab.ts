import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { DbTestResponse } from '../../core/models/db-config.model';
import { TallyConfigPayload, TallyTestResponse } from '../../core/models/tally-config.model';
import { DbConfigService } from '../../core/services/db-config.service';
import { TallyConfigService } from '../../core/services/tally-config.service';
import { extractApiErrorMessage, parseFieldErrors } from '../../core/utils/api-error';
import { PageGate } from '../../shared/components/page-gate/page-gate';

type TallyField = 'host' | 'port' | 'company' | 'timeout_seconds';
type LoadPhase = 'loading' | 'ready' | 'failed';

const FIELD_ORDER: readonly TallyField[] = ['host', 'port', 'company', 'timeout_seconds'];

interface FormSnapshot {
  host: string;
  port: number | null;
  company: string;
  timeout_seconds: number | null;
}

@Component({
  selector: 'app-connections-tab',
  standalone: true,
  imports: [FormsModule, PageGate],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../styles/settings.css',
  templateUrl: './connections-tab.html',
})
export class ConnectionsTab {
  readonly dbConfigService = inject(DbConfigService);
  readonly tallyConfigService = inject(TallyConfigService);
  private readonly destroyRef = inject(DestroyRef);

  // Tally connection state
  readonly host = signal('localhost');
  readonly port = signal<number | null>(9000);
  readonly company = signal('');
  readonly timeoutSeconds = signal<number | null>(30);

  readonly loadPhase = signal<LoadPhase>('loading');
  readonly loadError = signal<string | null>(null);
  readonly isTestingTally = signal(false);
  readonly isSavingTally = signal(false);
  readonly isRemovingTally = signal(false);
  readonly confirmRemove = signal(false);
  readonly tallyTestResult = signal<TallyTestResponse | null>(null);
  readonly tallyError = signal<string | null>(null);
  readonly tallySuccess = signal<string | null>(null);

  private readonly savedSnapshot = signal<FormSnapshot | null>(null);
  private readonly touched = signal<Partial<Record<TallyField, boolean>>>({});
  private readonly attempted = signal(false);
  private readonly serverFieldErrors = signal<Partial<Record<TallyField, string>>>({});

  // Firestore status state
  readonly isTestingDb = signal(false);
  readonly isRefreshingDb = signal(false);
  readonly dbTestResult = signal<DbTestResponse | null>(null);
  readonly dbError = signal<string | null>(null);

  readonly isTallyConfigured = computed(() => this.tallyConfigService.isConfigured());
  readonly dbConfig = computed(() => this.dbConfigService.config());
  readonly isDbConfigured = computed(() => this.dbConfigService.isConfigured());

  readonly dbModeLabel = computed(() => {
    const mode = this.dbConfig()?.mode;
    if (mode === 'emulator') return 'Local Emulator';
    if (mode === 'cloud') return 'Cloud Firestore';
    return 'Not configured';
  });

  readonly dbCredentialsLabel = computed(() => {
    const source = this.dbConfig()?.credentials_source;
    if (source === 'emulator') return 'Local emulator (anonymous)';
    if (source === 'service_account') return 'Service account (GOOGLE_APPLICATION_CREDENTIALS)';
    if (source === 'adc') return 'Application Default Credentials (ADC)';
    return 'None';
  });

  readonly isTallyDirty = computed(() => {
    const saved = this.savedSnapshot();
    if (!saved) return false;
    return (
      this.host().trim() !== saved.host ||
      this.port() !== saved.port ||
      this.company().trim() !== saved.company ||
      this.timeoutSeconds() !== saved.timeout_seconds
    );
  });

  readonly fieldErrors = computed(() => {
    const errors: Partial<Record<TallyField, string>> = { ...this.serverFieldErrors() };
    const add = (field: TallyField, message: string) => {
      if (!errors[field]) errors[field] = message;
    };
    if (!this.host().trim()) add('host', 'Host is required.');
    const port = this.port();
    if (port === null || !Number.isInteger(port) || port < 1 || port > 65535) {
      add('port', 'Port must be between 1 and 65535.');
    }
    const timeout = this.timeoutSeconds();
    if (timeout === null || !Number.isInteger(timeout) || timeout < 1 || timeout > 300) {
      add('timeout_seconds', 'Timeout must be between 1 and 300 seconds.');
    }
    if (!this.attempted()) {
      for (const field of Object.keys(errors) as TallyField[]) {
        if (!this.touched()[field]) delete errors[field];
      }
    }
    return errors;
  });

  constructor() {
    this.loadAll(false);
  }

  hasUnsavedChanges(): boolean {
    return this.isTallyDirty();
  }

  touch(field: TallyField): void {
    this.touched.update((t) => ({ ...t, [field]: true }));
  }

  retryLoad(): void {
    this.loadPhase.set('loading');
    this.loadAll(true);
  }

  testTally(): void {
    if (!this.validateTally()) return;
    this.clearTallyNotices();
    this.isTestingTally.set(true);
    this.tallyConfigService
      .testConnection(this.tallyPayload())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          this.isTestingTally.set(false);
          this.tallyTestResult.set(result);
        },
        error: (err: HttpErrorResponse) => {
          this.isTestingTally.set(false);
          this.applyTallyError(err);
        },
      });
  }

  saveTally(): void {
    if (!this.validateTally()) return;
    this.clearTallyNotices();
    this.isSavingTally.set(true);
    this.tallyConfigService
      .save(this.tallyPayload())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (config) => {
          this.isSavingTally.set(false);
          this.applyLoadedTally(config.host, config.port, config.company, config.timeout_seconds);
          this.tallySuccess.set(
            `Tally connection saved — Langhar will sync from ${config.host}:${config.port}` +
              (config.company ? ` (company '${config.company}').` : '.'),
          );
        },
        error: (err: HttpErrorResponse) => {
          this.isSavingTally.set(false);
          this.applyTallyError(err);
        },
      });
  }

  removeTally(): void {
    if (!this.confirmRemove()) {
      this.confirmRemove.set(true);
      return;
    }
    this.clearTallyNotices();
    this.isRemovingTally.set(true);
    this.tallyConfigService
      .remove()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.isRemovingTally.set(false);
          this.confirmRemove.set(false);
          this.resetTallyForm();
          this.loadAll(true);
        },
        error: (err: HttpErrorResponse) => {
          this.isRemovingTally.set(false);
          this.applyTallyError(err);
        },
      });
  }

  cancelRemove(): void {
    this.confirmRemove.set(false);
  }

  dismissTallyNotices(): void {
    this.clearTallyNotices();
  }

  testDb(): void {
    this.clearDbNotices();
    this.isTestingDb.set(true);
    this.dbConfigService
      .testConnection()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          this.isTestingDb.set(false);
          this.dbTestResult.set(result);
        },
        error: (err: HttpErrorResponse) => {
          this.isTestingDb.set(false);
          this.dbError.set(
            extractApiErrorMessage(err, 'Could not test the Firestore connection. Please try again.'),
          );
        },
      });
  }

  refreshDb(): void {
    this.clearDbNotices();
    this.isRefreshingDb.set(true);
    this.dbConfigService
      .load()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => this.isRefreshingDb.set(false),
        error: (err: HttpErrorResponse) => {
          this.isRefreshingDb.set(false);
          this.dbError.set(
            extractApiErrorMessage(err, 'Could not refresh the Firestore configuration.'),
          );
        },
      });
  }

  dismissDbNotices(): void {
    this.clearDbNotices();
  }

  private loadAll(force = false): void {
    const db$ = force ? this.dbConfigService.load() : this.dbConfigService.ensureLoaded();
    const tally$ = force ? this.tallyConfigService.load() : this.tallyConfigService.ensureLoaded();
    forkJoin({ db: db$, tally: tally$ })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ tally }) => {
          this.loadPhase.set('ready');
          if (tally.configured) {
            this.applyLoadedTally(tally.host, tally.port, tally.company, tally.timeout_seconds);
          } else {
            this.savedSnapshot.set(this.snapshotFromFields());
          }
        },
        error: () => {
          this.loadPhase.set('failed');
          this.loadError.set(
            'Could not reach the Langhar backend. Start the app server, then try again.',
          );
        },
      });
  }

  private applyLoadedTally(
    host: string,
    port: number,
    company: string,
    timeoutSeconds: number,
  ): void {
    this.host.set(host);
    this.port.set(port);
    this.company.set(company);
    this.timeoutSeconds.set(timeoutSeconds);
    this.savedSnapshot.set({
      host: host.trim(),
      port,
      company: company.trim(),
      timeout_seconds: timeoutSeconds,
    });
  }

  private snapshotFromFields(): FormSnapshot {
    return {
      host: this.host().trim(),
      port: this.port(),
      company: this.company().trim(),
      timeout_seconds: this.timeoutSeconds(),
    };
  }

  private resetTallyForm(): void {
    this.host.set('localhost');
    this.port.set(9000);
    this.company.set('');
    this.timeoutSeconds.set(30);
    this.savedSnapshot.set(this.snapshotFromFields());
    this.touched.set({});
    this.attempted.set(false);
  }

  private tallyPayload(): TallyConfigPayload {
    return {
      host: this.host().trim(),
      port: this.port() ?? 0,
      company: this.company().trim(),
      timeout_seconds: this.timeoutSeconds() ?? 0,
    };
  }

  private validateTally(): boolean {
    this.attempted.set(true);
    this.serverFieldErrors.set({});
    return Object.keys(this.fieldErrors()).length === 0;
  }

  private applyTallyError(err: HttpErrorResponse): void {
    const parsed = parseFieldErrors(
      err,
      FIELD_ORDER,
      'Could not save the Tally connection. Please try again.',
    );
    this.serverFieldErrors.set(parsed.fieldErrors);
    this.tallyError.set(parsed.general);
    if (Object.keys(parsed.fieldErrors).length > 0) this.attempted.set(true);
  }

  private clearTallyNotices(): void {
    this.tallyTestResult.set(null);
    this.tallyError.set(null);
    this.tallySuccess.set(null);
  }

  private clearDbNotices(): void {
    this.dbTestResult.set(null);
    this.dbError.set(null);
  }
}
