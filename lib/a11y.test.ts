import test from "node:test";
import assert from "node:assert/strict";
import {
  isAnyModalOpen,
  isEditableShortcutTarget,
  isGlobalShortcutBlocked,
  isInteractiveShortcutTarget,
} from "./a11y.ts";

test("editable shortcut targets include inputs, textareas, selects and contenteditable", () => {
  assert.equal(isEditableShortcutTarget({ tagName: "INPUT" }), true);
  assert.equal(isEditableShortcutTarget({ tagName: "textarea" }), true);
  assert.equal(isEditableShortcutTarget({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(isEditableShortcutTarget({ tagName: "DIV" }), false);
  assert.equal(isEditableShortcutTarget(null), false);
});

test("interactive targets are protected so Space/Enter activates focused controls", () => {
  const button = {
    tagName: "SPAN",
    closest: (selector: string) => (selector.includes("button") ? {} : null),
  };
  assert.equal(isInteractiveShortcutTarget(button), true);
  assert.equal(isInteractiveShortcutTarget({ tagName: "MAIN" }), false);
  assert.equal(
    isInteractiveShortcutTarget({
      tagName: "DIV",
      closest: () => {
        throw new Error("unsupported");
      },
    }),
    false,
  );
});

test("global shortcuts are blocked while any aria-modal dialog is open", () => {
  const openModalDoc = {
    querySelector: (selector: string) =>
      selector.includes("aria-modal") ? {} : null,
  };
  const emptyDoc = { querySelector: () => null };
  assert.equal(isAnyModalOpen(openModalDoc), true);
  assert.equal(isAnyModalOpen(emptyDoc), false);
  assert.equal(isAnyModalOpen(null), false);
  assert.equal(isAnyModalOpen({ querySelector: () => null }), false);
  assert.equal(isGlobalShortcutBlocked({ tagName: "MAIN" }, openModalDoc), true);
  assert.equal(isGlobalShortcutBlocked({ tagName: "MAIN" }, emptyDoc), false);
  assert.equal(isGlobalShortcutBlocked({ tagName: "BUTTON" }, emptyDoc), false);
});
