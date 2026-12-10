/**
 * Attaches light-dismiss (click outside dialog bounds) when the browser lacks
 * native `closedby="any"` support. Uses pointerdown + pointerup outside the
 * dialog box so dragging text selection onto the backdrop never closes it.
 */
export function attachLightDismissFallback(
  dialog: HTMLDialogElement,
  onClose: () => void,
): () => void {
  if ('closedBy' in HTMLDialogElement.prototype) {
    return () => {};
  }

  let pressedOutside = false;
  const isOutside = (event: PointerEvent): boolean => {
    const rect = dialog.getBoundingClientRect();
    return (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    );
  };

  const onPointerDown = (event: PointerEvent): void => {
    pressedOutside = isOutside(event);
  };
  const onPointerUp = (event: PointerEvent): void => {
    if (pressedOutside && isOutside(event)) {
      onClose();
    }
    pressedOutside = false;
  };

  dialog.addEventListener('pointerdown', onPointerDown);
  dialog.addEventListener('pointerup', onPointerUp);
  return () => {
    dialog.removeEventListener('pointerdown', onPointerDown);
    dialog.removeEventListener('pointerup', onPointerUp);
  };
}
