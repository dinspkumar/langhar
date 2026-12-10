import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { SyncStep } from '../../../core/models/sync.model';
import { statusLabel, stepIcon, stepLabel } from '../../../core/utils/sync-format';

@Component({
  selector: 'app-sync-steps',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <ol class="sync-steps">
      @for (step of steps(); track step.name) {
        <li class="sync-step sync-step-{{ step.status }}">
          <span class="material-symbols-outlined sync-step-icon" aria-hidden="true">{{
            stepIcon(step.status)
          }}</span>
          <span class="sync-step-main">
            <span class="sync-step-name">{{ stepLabel(step.name) }}</span>
            @if (step.error) {
              <span class="sync-step-error">{{ step.error }}</span>
            }
          </span>
          <span class="sync-step-status">{{ statusLabel(step.status) }}</span>
          <span class="sync-step-count">
            @if (step.count > 0) {
              {{ step.count }}
            }
          </span>
        </li>
      }
    </ol>
  `,
  styles: `
    .sync-steps {
      display: grid;
      gap: 6px;
      margin: 0;
      padding: 0;
      list-style: none;
    }

    .sync-step {
      display: flex;
      align-items: center;
      gap: 10px;
      border: 1px solid var(--line);
      border-radius: 9px;
      padding: 0.55rem 0.75rem;
      background: #fff;
      font-size: 0.78rem;
    }

    .sync-step-icon {
      flex: none;
      font-size: 1.15rem;
      color: #b9ab87;
    }

    .sync-step-succeeded .sync-step-icon {
      color: #368456;
    }

    .sync-step-running .sync-step-icon {
      color: var(--accent);
    }

    .sync-step-failed .sync-step-icon {
      color: #b3261e;
    }

    .sync-step-main {
      display: grid;
      flex: 1;
      min-width: 0;
      gap: 2px;
    }

    .sync-step-name {
      color: #393529;
      font-weight: 650;
    }

    .sync-step-error {
      color: #984c43;
      font-size: 0.72rem;
      overflow-wrap: anywhere;
    }

    .sync-step-status {
      flex: none;
      color: var(--muted);
      font-size: 0.7rem;
      font-weight: 650;
      text-transform: capitalize;
    }

    .sync-step-count {
      flex: none;
      min-width: 2.2rem;
      color: #393529;
      font-weight: 700;
      text-align: right;
      font-variant-numeric: tabular-nums;
    }

    .sync-step-pending,
    .sync-step-skipped {
      opacity: 0.65;
    }
  `,
})
export class SyncSteps {
  readonly steps = input.required<SyncStep[]>();

  protected readonly stepLabel = stepLabel;
  protected readonly stepIcon = stepIcon;
  protected readonly statusLabel = statusLabel;
}
