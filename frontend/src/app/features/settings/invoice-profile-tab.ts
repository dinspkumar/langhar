import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnDestroy,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { CompanyProfile, CompanyProfileUpdate } from '../../core/models/company.model';
import { TallyConfigService } from '../../core/services/tally-config.service';
import { TallyDataService } from '../../core/services/tally-data.service';
import { parseFieldErrors } from '../../core/utils/api-error';
import { PageGate } from '../../shared/components/page-gate/page-gate';

type ProfileField =
  | 'company_name'
  | 'tagline'
  | 'address'
  | 'state'
  | 'gstin'
  | 'pan'
  | 'phone'
  | 'email';

type FieldErrors = Partial<Record<ProfileField, string>>;
type LoadPhase = 'loading' | 'ready' | 'failed';

const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$/;
const PAN_PATTERN = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const EDITABLE_FIELD_ORDER: readonly ProfileField[] = [
  'company_name',
  'tagline',
  'address',
  'state',
  'gstin',
  'pan',
  'phone',
  'email',
];

function normalizeCode(value: string): string {
  return value.replace(/\s+/g, '').toUpperCase();
}

function profileSnapshot(profile: CompanyProfile): CompanyProfileUpdate {
  return {
    company_name: profile.company_name ?? '',
    tagline: profile.tagline ?? '',
    address: profile.address ?? '',
    state: profile.state ?? '',
    gstin: normalizeCode(profile.gstin ?? ''),
    pan: normalizeCode(profile.pan ?? ''),
    phone: profile.phone ?? '',
    email: profile.email ?? '',
  };
}

@Component({
  selector: 'app-invoice-profile-tab',
  standalone: true,
  imports: [FormsModule, PageGate],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrls: ['../../styles/settings.css', './invoice-profile-tab.css'],
  templateUrl: './invoice-profile-tab.html',
})
export class InvoiceProfileTab implements OnDestroy {
  private readonly tallyDataService = inject(TallyDataService);
  readonly tallyConfigService = inject(TallyConfigService);
  private readonly destroyRef = inject(DestroyRef);

  readonly company_name = signal('');
  readonly tagline = signal('');
  readonly address = signal('');
  readonly state = signal('');
  readonly gstin = signal('');
  readonly pan = signal('');
  readonly phone = signal('');
  readonly email = signal('');

  private readonly savedValues = signal<CompanyProfileUpdate | null>(null);
  private readonly touched = signal<Partial<Record<ProfileField, boolean>>>({});
  private readonly saveAttempted = signal(false);
  private readonly serverFieldErrors = signal<FieldErrors>({});

  readonly loadPhase = signal<LoadPhase>('loading');
  readonly loadError = signal<string | null>(null);
  readonly isSaving = signal(false);
  readonly saveError = signal<string | null>(null);
  readonly saveSuccessVisible = signal(false);

  private saveNoticeTimer: ReturnType<typeof setTimeout> | null = null;

  constructor() {
    this.loadProfile();
  }

  readonly visibleErrors = computed<FieldErrors>(() => {
    const errors: FieldErrors = {};
    const attempted = this.saveAttempted();
    const touched = this.touched();

    if ((attempted || touched.company_name) && !this.company_name().trim()) {
      errors.company_name = 'Company name is required — it is printed on every invoice.';
    }
    if ((attempted || touched.address) && !this.address().trim()) {
      errors.address = 'Address is required — it is printed on every invoice.';
    }
    const gstin = this.gstin().trim();
    if ((attempted || touched.gstin) && gstin && !GSTIN_PATTERN.test(gstin)) {
      errors.gstin = 'GSTIN must be exactly 15 characters, e.g. 33ABCDE1234F1Z5.';
    }
    const pan = this.pan().trim();
    if ((attempted || touched.pan) && pan && !PAN_PATTERN.test(pan)) {
      errors.pan = 'PAN must be 10 characters, e.g. ABCDE1234F.';
    }
    const email = this.email().trim();
    if ((attempted || touched.email) && email && !EMAIL_PATTERN.test(email)) {
      errors.email = 'Enter a valid email address, or leave it empty.';
    }

    return { ...errors, ...this.serverFieldErrors() };
  });

  readonly isDirty = computed(() => {
    const saved = this.savedValues();
    if (!saved) return false;
    return (
      this.company_name().trim() !== saved.company_name ||
      this.tagline().trim() !== saved.tagline ||
      this.address().trim() !== saved.address ||
      this.state().trim() !== saved.state ||
      normalizeCode(this.gstin()) !== saved.gstin ||
      normalizeCode(this.pan()) !== saved.pan ||
      this.phone().trim() !== saved.phone ||
      this.email().trim() !== saved.email
    );
  });

  hasUnsavedChanges(): boolean {
    return this.isDirty();
  }

  setField(field: ProfileField, value: string): void {
    if (field === 'gstin' || field === 'pan') value = normalizeCode(value);
    this[field].set(value);
    this.hideSaveNotice();
    this.saveError.set(null);
    this.serverFieldErrors.update((errors) => {
      if (!errors[field]) return errors;
      const next = { ...errors };
      delete next[field];
      return next;
    });
  }

  markTouched(field: ProfileField): void {
    this.touched.update((map) => (map[field] ? map : { ...map, [field]: true }));
  }

  retryLoad(): void {
    this.loadPhase.set('loading');
    this.loadError.set(null);
    this.loadProfile();
  }

  revertChanges(): void {
    if (this.isSaving()) return;
    const saved = this.savedValues();
    if (saved) this.applyValues(saved);
  }

  saveProfile(): void {
    if (this.isSaving()) return;

    this.saveAttempted.set(true);
    this.saveError.set(null);
    this.serverFieldErrors.set({});

    const errors = this.visibleErrors();
    if (Object.keys(errors).length > 0) {
      this.saveError.set(
        'Some details need another look. Fix the highlighted fields and save again.',
      );
      this.focusFirstInvalid(errors);
      return;
    }

    const payload: CompanyProfileUpdate = {
      company_name: this.company_name().trim(),
      tagline: this.tagline().trim(),
      address: this.address().trim(),
      state: this.state().trim(),
      gstin: normalizeCode(this.gstin()),
      pan: normalizeCode(this.pan()),
      phone: this.phone().trim(),
      email: this.email().trim(),
    };

    this.isSaving.set(true);
    this.tallyDataService
      .saveCompanyProfile(payload)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (profile) => {
          this.isSaving.set(false);
          this.applyProfile(profile);
          this.showSaveNotice();
        },
        error: (err: HttpErrorResponse) => {
          this.isSaving.set(false);
          const { fieldErrors, general } = parseFieldErrors(
            err,
            EDITABLE_FIELD_ORDER,
            'Could not save your invoice details. Please try again.',
          );
          if (Object.keys(fieldErrors).length > 0) {
            this.serverFieldErrors.set(fieldErrors);
            this.saveError.set(
              'Some details need another look. Fix the highlighted fields and save again.',
            );
            this.focusFirstInvalid(this.visibleErrors());
          } else {
            this.saveError.set(
              general ?? 'Could not save your invoice details. Please try again.',
            );
          }
        },
      });
  }

  ngOnDestroy(): void {
    this.hideSaveNotice();
  }

  private loadProfile(): void {
    this.tallyDataService
      .getCompanyProfile()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (profile) => {
          this.applyProfile(profile);
          this.loadPhase.set('ready');
        },
        error: () => {
          this.loadError.set(
            'Could not reach the Langhar backend. Start the app server, then try again.',
          );
          this.loadPhase.set('failed');
        },
      });
  }

  private applyProfile(profile: CompanyProfile): void {
    const snapshot = profileSnapshot(profile);
    this.savedValues.set(snapshot);
    this.applyValues(snapshot);
  }

  private applyValues(values: CompanyProfileUpdate): void {
    this.company_name.set(values.company_name);
    this.tagline.set(values.tagline);
    this.address.set(values.address);
    this.state.set(values.state);
    this.gstin.set(values.gstin);
    this.pan.set(values.pan);
    this.phone.set(values.phone);
    this.email.set(values.email);
    this.touched.set({});
    this.saveAttempted.set(false);
    this.serverFieldErrors.set({});
    this.saveError.set(null);
    this.hideSaveNotice();
  }

  private focusFirstInvalid(errors: FieldErrors): void {
    for (const field of EDITABLE_FIELD_ORDER) {
      if (!errors[field]) continue;
      const el = document.getElementById(`settings-${field}`) as
        | HTMLInputElement
        | HTMLTextAreaElement
        | null;
      el?.focus();
      break;
    }
  }

  private showSaveNotice(): void {
    this.hideSaveNotice();
    this.saveSuccessVisible.set(true);
    this.saveNoticeTimer = setTimeout(() => {
      this.saveSuccessVisible.set(false);
      this.saveNoticeTimer = null;
    }, 5000);
  }

  private hideSaveNotice(): void {
    if (this.saveNoticeTimer) {
      clearTimeout(this.saveNoticeTimer);
      this.saveNoticeTimer = null;
    }
    if (this.saveSuccessVisible()) this.saveSuccessVisible.set(false);
  }
}
