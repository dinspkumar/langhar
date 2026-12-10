import { ChangeDetectionStrategy, Component, input } from '@angular/core';

export type GateMode = 'loading' | 'error' | 'empty';

@Component({
  selector: 'app-page-gate',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section
      class="tally-gate"
      [attr.role]="mode() === 'loading' ? 'status' : null"
      [attr.aria-live]="mode() === 'loading' ? 'polite' : null"
      [attr.aria-busy]="mode() === 'loading' ? 'true' : null"
    >
      <div class="tally-gate-card">
        <span
          class="tally-gate-icon"
          [class.tally-gate-icon-offline]="mode() === 'error'"
        >
          <span class="material-symbols-outlined" aria-hidden="true">{{
            mode() === 'error' ? 'cloud_off' : icon()
          }}</span>
        </span>
        <p class="page-kicker">{{ kicker() }}</p>
        <h1>{{ title() }}</h1>
        <p class="tally-gate-copy">{{ message() }}</p>
        @if (mode() === 'loading') {
          <div class="tally-loading-indicator"><span></span></div>
        } @else {
          <div class="gate-actions">
            <ng-content />
          </div>
        }
        @if (hint(); as note) {
          <small>{{ note }}</small>
        }
      </div>
    </section>
  `,
})
export class PageGate {
  readonly mode = input.required<GateMode>();
  readonly kicker = input.required<string>();
  readonly title = input.required<string>();
  readonly message = input.required<string>();
  readonly icon = input<string>('receipt_long');
  readonly hint = input<string | null>(null);
}
