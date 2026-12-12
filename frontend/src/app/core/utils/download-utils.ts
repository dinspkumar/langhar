/**
 * Triggers a browser file download for an existing URL (object URL or asset URL).
 */
export function triggerDownload(url: string, filename: string): void {
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  try {
    anchor.click();
  } finally {
    anchor.remove();
  }
}

/**
 * Triggers a browser download for a Blob and revokes the temporary object URL.
 */
export function downloadBlob(blob: Blob, filename: string, revokeDelayMs = 0): void {
  const url = URL.createObjectURL(blob);
  try {
    triggerDownload(url, filename);
  } finally {
    if (revokeDelayMs > 0) {
      setTimeout(() => URL.revokeObjectURL(url), revokeDelayMs);
    } else {
      URL.revokeObjectURL(url);
    }
  }
}
