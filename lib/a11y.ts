export interface ShortcutTargetLike {
  tagName?: string;
  isContentEditable?: boolean;
  closest?: (selector: string) => unknown;
}

export interface DocumentLike {
  querySelector?: (selector: string) => unknown;
}

const EDITABLE_TAGS = new Set(["INPUT", "TEXTAREA", "SELECT"]);

const INTERACTIVE_SELECTOR = [
  "button",
  "a[href]",
  "input",
  "select",
  "textarea",
  "summary",
  "[role='button']",
  "[role='slider']",
  "[role='tab']",
  "[role='checkbox']",
  "[role='switch']",
  "[contenteditable='true']",
].join(", ");

export function isEditableShortcutTarget(target: ShortcutTargetLike | null | undefined): boolean {
  if (!target) {
    return false;
  }
  const tag = (target.tagName || "").toUpperCase();
  return Boolean(target.isContentEditable || EDITABLE_TAGS.has(tag));
}

export function isInteractiveShortcutTarget(
  target: ShortcutTargetLike | null | undefined,
): boolean {
  if (!target) {
    return false;
  }
  if (isEditableShortcutTarget(target)) {
    return true;
  }
  if (typeof target.closest === "function") {
    try {
      return Boolean(target.closest(INTERACTIVE_SELECTOR));
    } catch {
      return false;
    }
  }
  return false;
}

export function isAnyModalOpen(doc?: DocumentLike | null): boolean {
  const scope =
    doc ?? (typeof document === "undefined" ? null : (document as unknown as DocumentLike));
  if (!scope || typeof scope.querySelector !== "function") {
    return false;
  }
  try {
    return Boolean(scope.querySelector('[role="dialog"][aria-modal="true"]'));
  } catch {
    return false;
  }
}

export function isGlobalShortcutBlocked(
  target: ShortcutTargetLike | null | undefined,
  doc?: DocumentLike | null,
): boolean {
  return isInteractiveShortcutTarget(target) || isAnyModalOpen(doc);
}
