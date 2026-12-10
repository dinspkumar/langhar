/**
 * Keyboard navigation for WAI-ARIA `role="tablist"` (`ArrowLeft`, `ArrowRight`,
 * `Home`, `End`) with manual or automatic tab selection.
 */
export function handleTablistKeydown<T extends string>(
  event: KeyboardEvent,
  tabs: readonly T[],
  activeTab: T,
  selectTab: (tab: T) => void,
  buttonSelector = '[role="tab"]',
): void {
  const index = tabs.indexOf(activeTab);
  if (index === -1) return;

  let nextIndex: number | null = null;
  if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length;
  else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length;
  else if (event.key === 'Home') nextIndex = 0;
  else if (event.key === 'End') nextIndex = tabs.length - 1;

  if (nextIndex === null) return;
  event.preventDefault();
  selectTab(tabs[nextIndex]);

  const tablist = event.currentTarget as HTMLElement | null;
  const buttons = tablist?.querySelectorAll<HTMLButtonElement>(buttonSelector);
  const target = buttons?.[nextIndex];
  target?.focus();
  target?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}
