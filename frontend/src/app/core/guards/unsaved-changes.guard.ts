import { CanDeactivateFn } from '@angular/router';

export interface UnsavedChangesHost {
  hasUnsavedChanges(): boolean;
}

export const unsavedChangesGuard: CanDeactivateFn<UnsavedChangesHost> = (component) => {
  if (!component || !component.hasUnsavedChanges()) return true;
  return window.confirm('Your settings have unsaved changes.\nLeave this page and discard them?');
};
