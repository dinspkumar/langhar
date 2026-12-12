import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  effect,
  inject,
  input,
  output,
  viewChild,
} from '@angular/core';
import { SafeResourceUrl } from '@angular/platform-browser';
import { attachLightDismissFallback } from '../../core/utils/dialog-utils';

@Component({
  selector: 'app-pdf-preview-modal',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <dialog
      #previewDialog
      class="pdf-preview-dialog"
      closedby="any"
      aria-labelledby="pdf-preview-title"
      (close)="onNativeClose()"
    >
      @if (previewUrl(); as url) {
        <div class="pdf-preview-shell">
          <header class="pdf-preview-header">
            <h1 id="pdf-preview-title">{{ title() }}</h1>
            <div class="pdf-preview-actions">
              <button class="button button-small" type="button" (click)="printPdf()">
                <span class="material-symbols-outlined" aria-hidden="true">print</span>Print
              </button>
              <button
                class="button button-small button-quiet"
                type="button"
                (click)="download.emit()"
                [attr.aria-label]="'Download ' + title()"
              >
                <span class="material-symbols-outlined" aria-hidden="true">download</span>Download
              </button>
              <button
                class="button button-small button-quiet"
                type="button"
                (click)="requestClose()"
                aria-label="Close PDF preview"
              >
                <span class="material-symbols-outlined" aria-hidden="true">close</span>
              </button>
            </div>
          </header>
          <iframe #pdfFrame class="pdf-preview-frame" [src]="url" [title]="title()"></iframe>
        </div>
      }
    </dialog>
  `,
  styles: `
    .pdf-preview-dialog {
      width: min(94dvw, 1180px);
      max-width: none;
      height: min(92dvh, 980px);
      max-height: none;
      margin: auto;
      overflow: hidden;
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 0;
      background: var(--surface);
      box-shadow: 0 20px 60px rgba(25, 21, 13, 0.3);
    }

    .pdf-preview-dialog::backdrop {
      background: rgba(35, 31, 22, 0.58);
    }

    .pdf-preview-shell {
      display: flex;
      height: 100%;
      min-height: 0;
      flex-direction: column;
    }

    .pdf-preview-header {
      display: flex;
      min-height: 60px;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      border-bottom: 1px solid var(--line);
      padding: 0.65rem 1rem 0.65rem 1.25rem;
    }

    .pdf-preview-header h1 {
      overflow: hidden;
      margin: 0;
      color: var(--text);
      font-size: 0.95rem;
      font-weight: 650;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .pdf-preview-actions {
      display: flex;
      flex: none;
      align-items: center;
      gap: 0.5rem;
    }

    .pdf-preview-actions button {
      min-height: 40px;
    }

    .pdf-preview-frame {
      width: 100%;
      min-height: 0;
      flex: 1;
      border: 0;
      background: #f2f0eb;
    }

    @media (max-width: 680px) {
      .pdf-preview-dialog {
        width: 100dvw;
        height: 100dvh;
        border-radius: 0;
      }
    }
  `,
})
export class PdfPreviewModal {
  readonly previewUrl = input<SafeResourceUrl | null>(null);
  readonly title = input('');

  readonly closed = output<void>();
  readonly download = output<void>();

  private readonly dialogRef = viewChild<ElementRef<HTMLDialogElement>>('previewDialog');
  private readonly pdfFrame = viewChild<ElementRef<HTMLIFrameElement>>('pdfFrame');
  private readonly destroyRef = inject(DestroyRef);
  private cleanupLightDismiss: (() => void) | null = null;

  constructor() {
    this.destroyRef.onDestroy(() => {
      this.cleanupLightDismiss?.();
      this.cleanupLightDismiss = null;
    });
    effect(() => {
      const url = this.previewUrl();
      const dialog = this.dialogRef()?.nativeElement;
      if (!dialog) return;

      if (url && !dialog.open) {
        dialog.showModal();
        this.cleanupLightDismiss?.();
        this.cleanupLightDismiss = attachLightDismissFallback(dialog, () => this.requestClose());
      } else if (!url && dialog.open) {
        this.cleanupLightDismiss?.();
        this.cleanupLightDismiss = null;
        dialog.close();
      }
    });
  }

  requestClose(): void {
    const dialog = this.dialogRef()?.nativeElement;
    if (dialog?.open) {
      dialog.close();
    } else {
      this.closed.emit();
    }
  }

  onNativeClose(): void {
    this.cleanupLightDismiss?.();
    this.cleanupLightDismiss = null;
    if (this.previewUrl() !== null) {
      this.closed.emit();
    }
  }

  printPdf(): void {
    this.pdfFrame()?.nativeElement.contentWindow?.print();
  }
}
