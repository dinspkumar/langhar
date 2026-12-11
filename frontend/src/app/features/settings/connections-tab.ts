import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import {
  DbConfigDetailsResponse,
  DbConfigPayload,
  DbTestResponse,
  EditableFirestoreMode,
} from '../../core/models/db-config.model';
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

interface DbFormSnapshot {
  mode: EditableFirestoreMode;
  project_id: string;
  database_id: string;
  emulator_host: string;
  credentials_path: string;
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

  // Firestore config & status state
  readonly dbMode = signal<EditableFirestoreMode>('emulator');
  readonly dbProjectId = signal('demo-langhar');
  readonly dbDatabaseId = signal('(default)');
  readonly dbEmulatorHost = signal('127.0.0.1:8080');
  readonly dbCredentialsPath = signal('');
  readonly dbSource = signal<'saved' | 'env' | 'none'>('none');

  readonly isTestingDb = signal(false);
  readonly isSavingDb = signal(false);
  readonly isResettingDb = signal(false);
  readonly isUploadingCreds = signal(false);
  readonly dbTestResult = signal<DbTestResponse | null>(null);
  readonly dbError = signal<string | null>(null);
  readonly dbSuccess = signal<string | null>(null);

  private readonly savedDbSnapshot = signal<DbFormSnapshot | null>(null);

  readonly isTallyConfigured = computed(() => this.tallyConfigService.isConfigured());
  readonly dbConfig = computed(() => this.dbConfigService.config());
  readonly isDbConfigured = computed(() => this.dbConfigService.isConfigured());

  readonly isDbDirty = computed(() => {
    const saved = this.savedDbSnapshot();
    if (!saved) return false;
    return (
      this.dbMode() !== saved.mode ||
      this.dbProjectId().trim() !== saved.project_id ||
      this.dbDatabaseId().trim() !== saved.database_id ||
      this.dbEmulatorHost().trim() !== saved.emulator_host ||
      this.dbCredentialsPath().trim() !== saved.credentials_path
    );
  });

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
    return this.isTallyDirty() || this.isDbDirty();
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

  setDbMode(mode: EditableFirestoreMode): void {
    this.clearDbNotices();
    this.dbMode.set(mode);
    if (mode === 'emulator') {
      if (!this.dbEmulatorHost().trim()) this.dbEmulatorHost.set('127.0.0.1:8080');
      if (!this.dbProjectId().trim()) this.dbProjectId.set('demo-langhar');
    } else if (this.dbProjectId().trim() === 'demo-langhar') {
      this.dbProjectId.set('');
    }
  }

  onCredentialsFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement | null;
    const file = input?.files?.[0];
    if (!file) return;

    this.clearDbNotices();
    this.isUploadingCreds.set(true);
    const reader = new FileReader();
    reader.onload = () => {
      const content = typeof reader.result === 'string' ? reader.result : '';
      this.dbConfigService
        .uploadCredentials(content)
        .pipe(takeUntilDestroyed(this.destroyRef))
        .subscribe({
          next: (res) => {
            this.isUploadingCreds.set(false);
            this.dbCredentialsPath.set(res.credentials_path);
            if (!this.dbProjectId().trim() && res.project_id) {
              this.dbProjectId.set(res.project_id);
            }
            this.dbSuccess.set('Service account JSON uploaded. Click Save to apply.');
          },
          error: (err: HttpErrorResponse) => {
            this.isUploadingCreds.set(false);
            this.dbError.set(
              extractApiErrorMessage(err, 'Could not upload service account JSON.'),
            );
          },
        });
    };
    reader.onerror = () => {
      this.isUploadingCreds.set(false);
      this.dbError.set('Could not read the selected file.');
    };
    reader.readAsText(file);
    if (input) input.value = '';
  }

  testDb(): void {
    this.clearDbNotices();
    this.isTestingDb.set(true);
    this.dbConfigService
      .testConnection(this.dbPayload())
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

  saveDb(): void {
    this.clearDbNotices();
    this.isSavingDb.set(true);
    this.dbConfigService
      .save(this.dbPayload())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (details) => {
          this.isSavingDb.set(false);
          this.applyLoadedDb(details);
          this.dbSuccess.set(
            details.mode === 'emulator'
              ? `Firestore saved — using local emulator (${details.emulator_host}).`
              : `Firestore saved — using Cloud Firestore project '${details.project_id}'.`,
          );
        },
        error: (err: HttpErrorResponse) => {
          this.isSavingDb.set(false);
          this.dbError.set(
            extractApiErrorMessage(err, 'Could not save the Firestore configuration.'),
          );
        },
      });
  }

  resetDb(): void {
    this.clearDbNotices();
    this.isResettingDb.set(true);
    this.dbConfigService
      .reset()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => {
          this.isResettingDb.set(false);
          this.loadAll(true);
          this.dbSuccess.set('Reverted to environment Firestore settings.');
        },
        error: (err: HttpErrorResponse) => {
          this.isResettingDb.set(false);
          this.dbError.set(
            extractApiErrorMessage(err, 'Could not reset the Firestore configuration.'),
          );
        },
      });
  }

  dismissDbNotices(): void {
    this.clearDbNotices();
  }

  private loadAll(force = false): void {
    const db$ = this.dbConfigService.loadDetails();
    const tally$ = force ? this.tallyConfigService.load() : this.tallyConfigService.ensureLoaded();
    forkJoin({ db: db$, tally: tally$ })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ db, tally }) => {
          this.loadPhase.set('ready');
          this.applyLoadedDb(db);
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

  private applyLoadedDb(details: DbConfigDetailsResponse): void {
    const mode: EditableFirestoreMode = details.mode === 'cloud' ? 'cloud' : 'emulator';
    const projectId = details.project_id || (mode === 'emulator' ? 'demo-langhar' : '');
    const databaseId = details.database_id || '(default)';
    const emulatorHost = details.emulator_host || (mode === 'emulator' ? '127.0.0.1:8080' : '');
    const credentialsPath = details.credentials_path || '';

    this.dbMode.set(mode);
    this.dbProjectId.set(projectId);
    this.dbDatabaseId.set(databaseId);
    this.dbEmulatorHost.set(emulatorHost);
    this.dbCredentialsPath.set(credentialsPath);
    this.dbSource.set(details.source);
    this.savedDbSnapshot.set({
      mode,
      project_id: projectId.trim(),
      database_id: databaseId.trim(),
      emulator_host: emulatorHost.trim(),
      credentials_path: credentialsPath.trim(),
    });
  }

  private dbPayload(): DbConfigPayload {
    const mode = this.dbMode();
    return {
      mode,
      project_id: this.dbProjectId().trim(),
      database_id: this.dbDatabaseId().trim() || '(default)',
      emulator_host: mode === 'emulator' ? this.dbEmulatorHost().trim() || '127.0.0.1:8080' : null,
      credentials_path: mode === 'cloud' ? this.dbCredentialsPath().trim() || null : null,
    };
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
    this.dbSuccess.set(null);
  }
}
