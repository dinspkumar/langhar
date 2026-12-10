import { HttpErrorResponse } from '@angular/common/http';

function parseErrorBody(err: HttpErrorResponse): unknown {
  const body: unknown = err?.error;
  if (typeof body === 'string') {
    try {
      return JSON.parse(body);
    } catch {
      return null;
    }
  }
  return body;
}

/**
 * Maps a FastAPI 422 detail array onto field-level error messages; anything
 * unmappable becomes a single general message.
 */
export function parseFieldErrors<F extends string>(
  err: HttpErrorResponse,
  allowedFields: readonly F[],
  fallback: string,
): {
  fieldErrors: Partial<Record<F, string>>;
  general: string | null;
} {
  const fieldErrors: Partial<Record<F, string>> = {};
  let general: string | null = null;
  const body = parseErrorBody(err);

  if (body && typeof body === 'object') {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === 'string') {
      general = detail;
    } else if (Array.isArray(detail)) {
      for (const item of detail as Array<{ loc?: unknown[]; msg?: unknown }>) {
        const message = String(item?.msg ?? 'Invalid value').replace(/^Value error,\s*/i, '');
        const rawField = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : null;
        const field = String(rawField ?? '').toLowerCase() as F;
        if (field && (allowedFields as readonly string[]).includes(field)) {
          fieldErrors[field] ??= message;
        } else if (!general) {
          general = message;
        }
      }
    }
  }

  if (!general && Object.keys(fieldErrors).length === 0) {
    general =
      err?.status === 0
        ? 'Could not reach the Langhar app. Check that the backend is running.'
        : fallback;
  }
  return { fieldErrors, general };
}

/** Extracts a single user-facing error message from a FastAPI error response. */
export function extractApiErrorMessage(err: HttpErrorResponse, fallback: string): string {
  const body = parseErrorBody(err);
  if (body && typeof body === 'object') {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: unknown };
      if (first?.msg) return String(first.msg).replace(/^Value error,\s*/i, '');
    }
  }
  if (err?.status === 0) {
    return 'Could not reach the Langhar app. Check that the backend is running.';
  }
  return fallback;
}
