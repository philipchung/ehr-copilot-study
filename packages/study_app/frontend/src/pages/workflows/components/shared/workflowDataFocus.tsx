import {
  createContext,
  type KeyboardEvent as ReactKeyboardEvent,
  type MutableRefObject,
  type ReactNode,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
} from "react";

import {
  useOptionalStudyAppTabInitialFocus,
  useOptionalStudyAppTabStop,
} from "../../../../components/focus/StudyAppTabScope";
import { sessionBrowserStorage } from "../../../../browserStorage";

export type WorkflowDataFocusScope = {
  surface: string;
  entityId: string;
  view: string;
};

export type WorkflowDataFocusFieldId = string;
export type WorkflowDataFocusDirection = "previous" | "next";

export type WorkflowDataFocusAction =
  | (() => boolean | void)
  | (() => Promise<boolean | void>);

export type WorkflowDataFocusRegistration = {
  fieldId: WorkflowDataFocusFieldId;
  fallbackOrder: number;
  elementRef?: MutableRefObject<HTMLElement | null>;
  focus?: WorkflowDataFocusAction;
};

export type WorkflowDataFocusFieldOptions = {
  enabled?: boolean;
  fieldId: WorkflowDataFocusFieldId;
  fallbackOrder: number;
  elementRef?: MutableRefObject<HTMLElement | null>;
  focus?: WorkflowDataFocusAction;
};

export type WorkflowDataFocusApi = {
  scope: WorkflowDataFocusScope;
  registerField: (registration: WorkflowDataFocusRegistration) => () => void;
  markLastEdited: (fieldId: WorkflowDataFocusFieldId) => void;
  getLastEditedFieldId: () => WorkflowDataFocusFieldId | null;
  focusField: (fieldId: WorkflowDataFocusFieldId) => Promise<boolean>;
  focusFirst: () => Promise<WorkflowDataFocusFieldId | null>;
  getActiveFieldId: () => WorkflowDataFocusFieldId | null;
  focusAdjacentField: (
    fieldId: WorkflowDataFocusFieldId,
    direction: WorkflowDataFocusDirection,
  ) => Promise<WorkflowDataFocusFieldId | null>;
  tryFocusAdjacentField: (
    fieldId: WorkflowDataFocusFieldId,
    direction: WorkflowDataFocusDirection,
  ) =>
    | WorkflowDataFocusFieldId
    | null
    | Promise<WorkflowDataFocusFieldId | null>;
  focusLastEditedOrFirst: () => Promise<WorkflowDataFocusFieldId | null>;
};

const WORKFLOW_DATA_FOCUS_STORAGE_PREFIX = "study-app:workflow-data-focus:v1";
const WORKFLOW_TAB_ENTRY_SELECTOR = '[data-workflow-tab-entry="true"]';
const WORKFLOW_MAIN_CONTENT_TAB_STOP_SELECTOR = [
  "[data-workflow-main-content] a[href]",
  "[data-workflow-main-content] button:not([disabled])",
  "[data-workflow-main-content] input:not([disabled])",
  "[data-workflow-main-content] select:not([disabled])",
  "[data-workflow-main-content] textarea:not([disabled])",
  "[data-workflow-main-content] [tabindex]",
].join(", ");
const WORKFLOW_RESIZE_HANDLE_SELECTOR = [
  ".column-resize-handle",
  ".dashboard-panel-resize-handle",
  ".plan-drawer-resize-handle",
  "[data-resize-handle]",
].join(", ");

type RegisteredWorkflowDataFocusField = WorkflowDataFocusRegistration & {
  registeredAt: number;
};

const WorkflowDataFocusContext = createContext<WorkflowDataFocusApi | null>(
  null,
);

function scopeStorageKey(scope: WorkflowDataFocusScope) {
  const scopeParts = [scope.surface, scope.entityId, scope.view].map(
    encodeURIComponent,
  );
  return `${WORKFLOW_DATA_FOCUS_STORAGE_PREFIX}:${scopeParts.join(":")}`;
}

function hasConnectedElement(registration: WorkflowDataFocusRegistration) {
  const element = registration.elementRef?.current;
  return element instanceof HTMLElement && element.isConnected;
}

function isActiveElementWithinRegistration(
  registration: WorkflowDataFocusRegistration,
) {
  const activeElement = document.activeElement;
  const element = registration.elementRef?.current;
  if (
    !(activeElement instanceof HTMLElement) ||
    !hasConnectedElement(registration) ||
    !element
  ) {
    return false;
  }
  return activeElement === element || element.contains(activeElement);
}

function isVisibleWorkflowContentTabStop(
  element: HTMLElement,
  options: { allowNegativeTabIndex?: boolean } = {},
) {
  if (
    !element.isConnected ||
    element.hidden ||
    element.getAttribute("aria-hidden") === "true"
  ) {
    return false;
  }
  const ownerWindow = element.ownerDocument.defaultView;
  let current: HTMLElement | null = element;
  while (current) {
    if (current.hidden || current.getAttribute("aria-hidden") === "true") {
      return false;
    }
    const style = ownerWindow?.getComputedStyle(current);
    if (
      style &&
      (style.display === "none" ||
        style.visibility === "hidden" ||
        style.visibility === "collapse")
    ) {
      return false;
    }
    current = current.parentElement;
  }
  return options.allowNegativeTabIndex || element.tabIndex >= 0;
}

function isNormalWorkflowContentTabStop(element: HTMLElement) {
  return (
    !element.closest(WORKFLOW_RESIZE_HANDLE_SELECTOR) &&
    isVisibleWorkflowContentTabStop(element)
  );
}

function focusFirstWorkflowMainContentTabStop() {
  const firstNormalTabStop = Array.from(
    document.querySelectorAll<HTMLElement>(
      WORKFLOW_MAIN_CONTENT_TAB_STOP_SELECTOR,
    ),
  ).find(isNormalWorkflowContentTabStop);
  if (firstNormalTabStop) {
    firstNormalTabStop.focus({ preventScroll: true });
    firstNormalTabStop.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    return (
      document.activeElement === firstNormalTabStop ||
      firstNormalTabStop.contains(document.activeElement)
    );
  }

  const explicitEntryTarget = document.querySelector<HTMLElement>(
    WORKFLOW_TAB_ENTRY_SELECTOR,
  );
  const candidate =
    explicitEntryTarget &&
    isVisibleWorkflowContentTabStop(explicitEntryTarget, {
      allowNegativeTabIndex: true,
    })
      ? explicitEntryTarget
      : null;
  if (!candidate) {
    return false;
  }
  candidate.focus({ preventScroll: true });
  candidate.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  return (
    document.activeElement === candidate ||
    candidate.contains(document.activeElement)
  );
}

function readLastEditedFieldId(scope: WorkflowDataFocusScope) {
  return sessionBrowserStorage.getString(scopeStorageKey(scope));
}

function writeLastEditedFieldId(
  scope: WorkflowDataFocusScope,
  fieldId: WorkflowDataFocusFieldId,
) {
  sessionBrowserStorage.setString(scopeStorageKey(scope), fieldId);
}

async function runFocusAction(registration: WorkflowDataFocusRegistration) {
  const result = runFocusActionImmediately(registration);
  return result instanceof Promise ? result : Promise.resolve(result);
}

function runFocusActionImmediately(
  registration: WorkflowDataFocusRegistration,
) {
  if (registration.focus) {
    const result = registration.focus();
    if (result instanceof Promise) {
      return result.then((resolvedResult) => resolvedResult !== false);
    }
    return result !== false;
  }

  const element = registration.elementRef?.current;
  if (!hasConnectedElement(registration) || !element) {
    return false;
  }

  element.focus();
  return document.activeElement === element;
}

function compareFallbackOrder(
  first: RegisteredWorkflowDataFocusField,
  second: RegisteredWorkflowDataFocusField,
) {
  if (first.fallbackOrder !== second.fallbackOrder) {
    return first.fallbackOrder - second.fallbackOrder;
  }
  return first.registeredAt - second.registeredAt;
}

function focusDirectionForArrowKey(
  key: string,
): WorkflowDataFocusDirection | null {
  if (key === "ArrowLeft" || key === "ArrowUp") {
    return "previous";
  }
  if (key === "ArrowRight" || key === "ArrowDown") {
    return "next";
  }
  return null;
}

function shouldHandleOrderedFocusNavigation(
  event: ReactKeyboardEvent<HTMLElement>,
) {
  return (
    !event.defaultPrevented && !event.altKey && !event.ctrlKey && !event.metaKey
  );
}

export function WorkflowDataFocusProvider({
  children,
  scope,
}: {
  children: ReactNode;
  scope: WorkflowDataFocusScope;
}) {
  const registryRef = useRef(
    new Map<WorkflowDataFocusFieldId, RegisteredWorkflowDataFocusField>(),
  );
  const registrationSequenceRef = useRef(0);
  const scopeKey = scopeStorageKey(scope);
  const previousScopeKeyRef = useRef(scopeKey);

  if (previousScopeKeyRef.current !== scopeKey) {
    registryRef.current.clear();
    previousScopeKeyRef.current = scopeKey;
  }

  const registerField = useCallback(
    (registration: WorkflowDataFocusRegistration) => {
      registrationSequenceRef.current += 1;
      const registeredAt = registrationSequenceRef.current;
      registryRef.current.set(registration.fieldId, {
        ...registration,
        registeredAt,
      });

      return () => {
        const current = registryRef.current.get(registration.fieldId);
        if (current?.registeredAt === registeredAt) {
          registryRef.current.delete(registration.fieldId);
        }
      };
    },
    [],
  );

  const markLastEdited = useCallback(
    (fieldId: WorkflowDataFocusFieldId) => {
      writeLastEditedFieldId(scope, fieldId);
    },
    [scope],
  );

  const getLastEditedFieldId = useCallback(
    () => readLastEditedFieldId(scope),
    [scope],
  );

  const focusField = useCallback(async (fieldId: WorkflowDataFocusFieldId) => {
    const registration = registryRef.current.get(fieldId);
    if (!registration) {
      return false;
    }
    return runFocusAction(registration);
  }, []);

  const getActiveFieldId = useCallback(() => {
    const registrations = Array.from(registryRef.current.values()).sort(
      compareFallbackOrder,
    );
    return (
      registrations.find((registration) =>
        isActiveElementWithinRegistration(registration),
      )?.fieldId ?? null
    );
  }, []);

  const focusFirst = useCallback(async () => {
    const registrations = Array.from(registryRef.current.values()).sort(
      compareFallbackOrder,
    );

    for (const candidate of registrations) {
      const focused = await runFocusAction(candidate);
      if (focused) {
        return candidate.fieldId;
      }
      registryRef.current.delete(candidate.fieldId);
    }

    return null;
  }, []);

  const continueFocusAdjacentField = useCallback(
    async (
      registrations: RegisteredWorkflowDataFocusField[],
      startIndex: number,
      step: number,
    ) => {
      for (
        let index = startIndex;
        index >= 0 && index < registrations.length;
        index += step
      ) {
        const candidate = registrations[index];
        const focused = await runFocusAction(candidate);
        if (focused) {
          return candidate.fieldId;
        }
        registryRef.current.delete(candidate.fieldId);
      }

      return null;
    },
    [],
  );

  const tryFocusAdjacentField = useCallback(
    (
      fieldId: WorkflowDataFocusFieldId,
      direction: WorkflowDataFocusDirection,
    ) => {
      const registrations = Array.from(registryRef.current.values()).sort(
        compareFallbackOrder,
      );
      const currentIndex = registrations.findIndex(
        (field) => field.fieldId === fieldId,
      );
      if (currentIndex === -1) {
        return focusFirst();
      }

      const step = direction === "previous" ? -1 : 1;
      for (
        let index = currentIndex + step;
        index >= 0 && index < registrations.length;
        index += step
      ) {
        const candidate = registrations[index];
        const focused = runFocusActionImmediately(candidate);
        if (focused instanceof Promise) {
          return focused.then((didFocus) => {
            if (didFocus) {
              return candidate.fieldId;
            }
            registryRef.current.delete(candidate.fieldId);
            return continueFocusAdjacentField(
              registrations,
              index + step,
              step,
            );
          });
        }
        if (focused) {
          return candidate.fieldId;
        }
        registryRef.current.delete(candidate.fieldId);
      }

      return null;
    },
    [continueFocusAdjacentField, focusFirst],
  );

  const focusAdjacentField = useCallback(
    (
      fieldId: WorkflowDataFocusFieldId,
      direction: WorkflowDataFocusDirection,
    ) => Promise.resolve(tryFocusAdjacentField(fieldId, direction)),
    [tryFocusAdjacentField],
  );

  const focusLastEditedOrFirst = useCallback(async () => {
    const registrations = Array.from(registryRef.current.values()).sort(
      compareFallbackOrder,
    );
    if (registrations.length === 0) {
      return null;
    }

    const lastEditedFieldId = readLastEditedFieldId(scope);
    const candidates = [
      ...(lastEditedFieldId
        ? registrations.filter((field) => field.fieldId === lastEditedFieldId)
        : []),
      ...registrations.filter((field) => field.fieldId !== lastEditedFieldId),
    ];

    for (const candidate of candidates) {
      const focused = await runFocusAction(candidate);
      if (focused) {
        return candidate.fieldId;
      }
      registryRef.current.delete(candidate.fieldId);
    }

    return null;
  }, [scope]);

  const api = useMemo<WorkflowDataFocusApi>(
    () => ({
      focusAdjacentField,
      focusField,
      focusFirst,
      focusLastEditedOrFirst,
      getActiveFieldId,
      getLastEditedFieldId,
      markLastEdited,
      registerField,
      scope,
      tryFocusAdjacentField,
    }),
    [
      focusAdjacentField,
      focusField,
      focusFirst,
      focusLastEditedOrFirst,
      getActiveFieldId,
      getLastEditedFieldId,
      markLastEdited,
      registerField,
      scope,
      tryFocusAdjacentField,
    ],
  );

  return (
    <WorkflowDataFocusContext.Provider value={api}>
      {children}
    </WorkflowDataFocusContext.Provider>
  );
}

export function useWorkflowDataFocus() {
  const context = useContext(WorkflowDataFocusContext);
  if (!context) {
    throw new Error(
      "useWorkflowDataFocus must be used within WorkflowDataFocusProvider.",
    );
  }
  return context;
}

export function useOptionalWorkflowDataFocus() {
  return useContext(WorkflowDataFocusContext);
}

export function useWorkflowDataFocusField({
  enabled = true,
  elementRef,
  fallbackOrder,
  fieldId,
  focus,
}: WorkflowDataFocusFieldOptions) {
  const {
    focusAdjacentField,
    markLastEdited,
    registerField,
    tryFocusAdjacentField,
  } = useWorkflowDataFocus();
  useOptionalStudyAppTabStop({
    enabled,
    elementRef,
    focus,
    id: `workflow-data:${fieldId}`,
    order: fallbackOrder,
  });

  useLayoutEffect(() => {
    if (!enabled) {
      return undefined;
    }
    return registerField({
      elementRef,
      fallbackOrder,
      fieldId,
      focus,
    });
  }, [elementRef, enabled, fallbackOrder, fieldId, focus, registerField]);

  const onKeyDown = useCallback(
    (event: ReactKeyboardEvent<HTMLElement>) => {
      if (
        enabled &&
        event.key === "Tab" &&
        shouldHandleOrderedFocusNavigation(event)
      ) {
        const focused = tryFocusAdjacentField(
          fieldId,
          event.shiftKey ? "previous" : "next",
        );
        if (focused !== null) {
          event.preventDefault();
          event.stopPropagation();
        }
        return;
      }

      const arrowDirection = focusDirectionForArrowKey(event.key);
      if (
        enabled &&
        arrowDirection &&
        shouldHandleOrderedFocusNavigation(event)
      ) {
        event.preventDefault();
        event.stopPropagation();
        void focusAdjacentField(fieldId, arrowDirection);
      }
    },
    [enabled, fieldId, focusAdjacentField, tryFocusAdjacentField],
  );
  const onTabKeyDown = useCallback(
    (event: ReactKeyboardEvent<HTMLElement>) => {
      if (
        !enabled ||
        event.key !== "Tab" ||
        !shouldHandleOrderedFocusNavigation(event)
      ) {
        return;
      }

      const focused = tryFocusAdjacentField(
        fieldId,
        event.shiftKey ? "previous" : "next",
      );
      if (focused === null) {
        return;
      }

      event.preventDefault();
      event.stopPropagation();
    },
    [enabled, fieldId, tryFocusAdjacentField],
  );

  return useMemo(
    () => ({
      markEdited: () => {
        if (enabled) {
          markLastEdited(fieldId);
        }
      },
      focusProps: {
        onBlur: () => undefined,
        onChange: () => {
          if (enabled) {
            markLastEdited(fieldId);
          }
        },
        onFocus: () => undefined,
        onKeyDown,
        onTabKeyDown,
      },
    }),
    [enabled, fieldId, markLastEdited, onKeyDown, onTabKeyDown],
  );
}

export function useOptionalWorkflowDataFocusField({
  enabled = true,
  elementRef,
  fallbackOrder,
  fieldId,
  focus,
}: WorkflowDataFocusFieldOptions) {
  const context = useOptionalWorkflowDataFocus();
  useOptionalStudyAppTabStop({
    enabled: Boolean(context) && enabled,
    elementRef,
    focus,
    id: `workflow-data:${fieldId}`,
    order: fallbackOrder,
  });

  useLayoutEffect(() => {
    if (!context || !enabled) {
      return undefined;
    }
    return context.registerField({
      elementRef,
      fallbackOrder,
      fieldId,
      focus,
    });
  }, [context, elementRef, enabled, fallbackOrder, fieldId, focus]);

  const onKeyDown = useCallback(
    (event: ReactKeyboardEvent<HTMLElement>) => {
      if (
        context &&
        enabled &&
        event.key === "Tab" &&
        shouldHandleOrderedFocusNavigation(event)
      ) {
        const focused = context.tryFocusAdjacentField(
          fieldId,
          event.shiftKey ? "previous" : "next",
        );
        if (focused !== null) {
          event.preventDefault();
          event.stopPropagation();
        }
        return;
      }

      const arrowDirection = focusDirectionForArrowKey(event.key);
      if (
        context &&
        enabled &&
        arrowDirection &&
        shouldHandleOrderedFocusNavigation(event)
      ) {
        event.preventDefault();
        event.stopPropagation();
        void context.focusAdjacentField(fieldId, arrowDirection);
      }
    },
    [context, enabled, fieldId],
  );
  const onTabKeyDown = useCallback(
    (event: ReactKeyboardEvent<HTMLElement>) => {
      if (
        !context ||
        !enabled ||
        event.key !== "Tab" ||
        !shouldHandleOrderedFocusNavigation(event)
      ) {
        return;
      }

      const focused = context.tryFocusAdjacentField(
        fieldId,
        event.shiftKey ? "previous" : "next",
      );
      if (focused === null) {
        return;
      }

      event.preventDefault();
      event.stopPropagation();
    },
    [context, enabled, fieldId],
  );

  return useMemo(
    () => ({
      markEdited: () => {
        if (enabled) {
          context?.markLastEdited(fieldId);
        }
      },
      focusProps: {
        onBlur: () => undefined,
        onChange: () => {
          if (enabled) {
            context?.markLastEdited(fieldId);
          }
        },
        onFocus: () => undefined,
        onKeyDown,
        onTabKeyDown,
      },
    }),
    [context, enabled, fieldId, onKeyDown, onTabKeyDown],
  );
}

export function WorkflowDataFocusTabEntryPoint({
  enabled = true,
}: {
  enabled?: boolean;
}) {
  const context = useWorkflowDataFocus();
  const focus = useCallback(
    () =>
      context
        .focusFirst()
        .then((fieldId) =>
          fieldId ? true : focusFirstWorkflowMainContentTabStop(),
        ),
    [context],
  );
  useOptionalStudyAppTabInitialFocus({ enabled, focus });
  return null;
}

export function clearWorkflowDataFocusState(scope: WorkflowDataFocusScope) {
  sessionBrowserStorage.remove(scopeStorageKey(scope));
}

export function clearAllWorkflowDataFocusState() {
  const keysToRemove = sessionBrowserStorage
    .keys()
    .filter((key) => key.startsWith(`${WORKFLOW_DATA_FOCUS_STORAGE_PREFIX}:`));
  for (const key of keysToRemove) {
    sessionBrowserStorage.remove(key);
  }
}
