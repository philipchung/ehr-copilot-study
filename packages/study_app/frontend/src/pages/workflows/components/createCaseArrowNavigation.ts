import type { KeyboardEvent } from "react";

export const CREATE_CASE_NAV_ATTRIBUTE = "data-create-case-nav";

const CREATE_CASE_NAV_SELECTOR = `[${CREATE_CASE_NAV_ATTRIBUTE}]`;

const CREATE_CASE_NAV_GRID = [
  ["rater_service", "patient_mrn"],
  ["patient_first_name", "patient_last_name"],
  ["patient_dob", "procedure_date"],
  ["surgical_specialty:0", "surgical_specialty:1"],
  ["surgical_specialty:2", "surgical_specialty:3"],
  ["surgical_specialty:4", "surgical_specialty:5"],
  ["surgical_specialty:6", "surgical_specialty:7"],
  ["procedure_name"],
  ["case_classification:0", "case_classification:1"],
  ["participant_picker"],
  ["submit"],
] as const;

type CreateCaseNavigationDirection = "up" | "down" | "left" | "right";

export function handleCreateCaseKeyboardNavigation(event: KeyboardEvent<HTMLFormElement>) {
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) {
    return;
  }

  if (event.key === "Enter" && handleCreateCaseEnterActivation(event)) {
    return;
  }

  const direction = navigationDirectionForKey(event.key);
  if (!direction) {
    return;
  }

  const target = event.target;
  if (!(target instanceof HTMLElement) || !shouldNavigateFromTarget(target, direction)) {
    return;
  }

  const currentControl = target.closest(CREATE_CASE_NAV_SELECTOR);
  const form = event.currentTarget;
  if (!(currentControl instanceof HTMLElement) || !(form instanceof HTMLFormElement)) {
    return;
  }

  const currentKey = currentControl.dataset.createCaseNav;
  if (!currentKey) {
    return;
  }

  const currentPosition = positionForKey(currentKey);
  if (!currentPosition) {
    return;
  }

  const targetKey = targetKeyForDirection(currentPosition, direction, form);
  if (!targetKey) {
    return;
  }

  const focusTarget = findFocusableControl(form, targetKey);
  if (!focusTarget) {
    return;
  }

  event.preventDefault();
  event.stopPropagation();
  focusTarget.focus();
}

function handleCreateCaseEnterActivation(event: KeyboardEvent<HTMLFormElement>) {
  const target = event.target;
  if (!(target instanceof HTMLInputElement) || target.disabled) {
    return false;
  }

  if (target.type === "radio") {
    event.preventDefault();
    event.stopPropagation();
    target.click();
    return true;
  }

  if (target.type === "date") {
    event.preventDefault();
    event.stopPropagation();
    target.focus();
    try {
      target.showPicker?.();
    } catch {
      // Some browsers expose showPicker but reject it outside supported gestures.
    }
    return true;
  }

  return false;
}

function navigationDirectionForKey(key: string): CreateCaseNavigationDirection | null {
  if (key === "ArrowUp") {
    return "up";
  }
  if (key === "ArrowDown") {
    return "down";
  }
  if (key === "ArrowLeft") {
    return "left";
  }
  if (key === "ArrowRight") {
    return "right";
  }
  return null;
}

function shouldNavigateFromTarget(
  target: HTMLElement,
  direction: CreateCaseNavigationDirection,
) {
  if (target instanceof HTMLTextAreaElement) {
    return isTextEntryAtNavigationBoundary(target, direction);
  }
  if (isTextInput(target)) {
    return direction === "up" || direction === "down"
      ? true
      : isTextEntryAtNavigationBoundary(target, direction);
  }
  return (
    target instanceof HTMLSelectElement ||
    target instanceof HTMLButtonElement ||
    target instanceof HTMLInputElement
  );
}

function isTextInput(target: HTMLElement): target is HTMLInputElement {
  return (
    target instanceof HTMLInputElement &&
    ![
      "button",
      "checkbox",
      "color",
      "date",
      "file",
      "hidden",
      "image",
      "radio",
      "range",
      "reset",
      "submit",
    ].includes(target.type)
  );
}

function isTextEntryAtNavigationBoundary(
  target: HTMLInputElement | HTMLTextAreaElement,
  direction: CreateCaseNavigationDirection,
) {
  const selectionStart = target.selectionStart;
  const selectionEnd = target.selectionEnd;
  if (selectionStart === null || selectionEnd === null || selectionStart !== selectionEnd) {
    return false;
  }

  if (direction === "left") {
    return selectionStart === 0;
  }
  if (direction === "right") {
    return selectionEnd === target.value.length;
  }
  if (direction === "up") {
    return !target.value.slice(0, selectionStart).includes("\n");
  }
  return !target.value.slice(selectionEnd).includes("\n");
}

function positionForKey(key: string) {
  for (const [rowIndex, row] of CREATE_CASE_NAV_GRID.entries()) {
    const columnIndex = (row as readonly string[]).indexOf(key);
    if (columnIndex >= 0) {
      return { rowIndex, columnIndex };
    }
  }
  return null;
}

function targetKeyForDirection(
  position: { rowIndex: number; columnIndex: number },
  direction: CreateCaseNavigationDirection,
  form: HTMLFormElement,
) {
  if (direction === "left" || direction === "right") {
    const row = CREATE_CASE_NAV_GRID[position.rowIndex];
    const targetColumnIndex =
      direction === "left" ? position.columnIndex - 1 : position.columnIndex + 1;
    const targetKey = row?.[targetColumnIndex];
    return targetKey && findFocusableControl(form, targetKey) ? targetKey : null;
  }

  const rowStep = direction === "up" ? -1 : 1;
  for (
    let rowIndex = position.rowIndex + rowStep;
    rowIndex >= 0 && rowIndex < CREATE_CASE_NAV_GRID.length;
    rowIndex += rowStep
  ) {
    const row = CREATE_CASE_NAV_GRID[rowIndex];
    const targetColumnIndex = Math.min(position.columnIndex, row.length - 1);
    const targetKey = row[targetColumnIndex];
    if (targetKey && findFocusableControl(form, targetKey)) {
      return targetKey;
    }
  }
  return null;
}

function findFocusableControl(form: HTMLFormElement, key: string) {
  return Array.from(form.querySelectorAll<HTMLElement>(CREATE_CASE_NAV_SELECTOR)).find(
    (element) =>
      element.dataset.createCaseNav === key &&
      !element.hasAttribute("disabled") &&
      element.tabIndex !== -1,
  );
}
