import {
  createContext,
  type MutableRefObject,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
} from "react";

export type StudyAppTabDirection = "next" | "previous";

export type StudyAppTabFocusAction =
  | (() => boolean | void)
  | (() => Promise<boolean | void>);

export type StudyAppTabStopRegistration = {
  id: string;
  order?: number;
  enabled?: boolean;
  elementRef?: MutableRefObject<HTMLElement | null>;
  focus?: StudyAppTabFocusAction;
};

export type StudyAppTabStopOptions = StudyAppTabStopRegistration;

export type StudyAppTabInitialFocusRegistration = {
  enabled?: boolean;
  focus: StudyAppTabFocusAction;
};

type RegisteredStudyAppTabStop = Required<
  Pick<StudyAppTabStopRegistration, "id">
> &
  Omit<StudyAppTabStopRegistration, "id"> & {
    registeredAt: number;
  };

type ResolvedStudyAppTabStop = {
  id: string;
  order: number;
  registeredAt: number;
  element: HTMLElement | null;
  focus?: StudyAppTabFocusAction;
};

type StudyAppTabScopeContextValue = {
  focusAdjacentFromActive: (
    direction: StudyAppTabDirection,
  ) => Promise<string | null>;
  focusFirst: () => Promise<string | null>;
  registerInitialFocus: (
    registration: StudyAppTabInitialFocusRegistration,
  ) => () => void;
  registerTabStop: (registration: StudyAppTabStopRegistration) => () => void;
};

const StudyAppTabScopeContext =
  createContext<StudyAppTabScopeContextValue | null>(null);

const STUDY_APP_TAB_REGION_SELECTOR = "[data-study-app-tab-region]";
const STUDY_APP_TAB_STOP_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

const DEFAULT_REGISTERED_ORDER = 0;
const ARROW_KEY_DIRECTIONS: Partial<Record<string, StudyAppTabDirection>> = {
  ArrowDown: "next",
  ArrowLeft: "previous",
  ArrowRight: "next",
  ArrowUp: "previous",
};

const ARROW_KEY_NATIVE_ROLES = new Set([
  "combobox",
  "grid",
  "listbox",
  "menu",
  "menubar",
  "radio",
  "slider",
  "spinbutton",
  "tab",
  "tablist",
  "textbox",
  "tree",
]);

function isHTMLElement(value: unknown): value is HTMLElement {
  return value instanceof HTMLElement;
}

function hasOpenModalDialog() {
  return Boolean(document.querySelector('[role="dialog"][aria-modal="true"]'));
}

function arrowKeyDirection(key: string) {
  return ARROW_KEY_DIRECTIONS[key] ?? null;
}

function shouldPreserveNativeArrowKeys(element: Element | null) {
  if (!(element instanceof HTMLElement)) {
    return false;
  }
  if (
    element instanceof HTMLInputElement ||
    element instanceof HTMLSelectElement ||
    element instanceof HTMLTextAreaElement
  ) {
    return true;
  }
  if (element.isContentEditable || element.closest("[contenteditable='true']")) {
    return true;
  }
  const role = element.getAttribute("role");
  return Boolean(role && ARROW_KEY_NATIVE_ROLES.has(role));
}

function isHiddenForTabScope(element: HTMLElement) {
  if (
    !element.isConnected ||
    element.hidden ||
    element.getAttribute("aria-hidden") === "true"
  ) {
    return true;
  }

  const ownerWindow = element.ownerDocument.defaultView;
  let current: HTMLElement | null = element;
  while (current) {
    if (current.hidden || current.getAttribute("aria-hidden") === "true") {
      return true;
    }
    const style = ownerWindow?.getComputedStyle(current);
    if (
      style &&
      (style.display === "none" ||
        style.visibility === "hidden" ||
        style.visibility === "collapse")
    ) {
      return true;
    }
    current = current.parentElement;
  }

  const rects = element.getClientRects();
  return rects.length === 0 && element.tabIndex < 0;
}

function isDisabledForTabScope(element: HTMLElement) {
  if (element.getAttribute("aria-disabled") === "true") {
    return true;
  }
  return element instanceof HTMLButtonElement ||
    element instanceof HTMLInputElement ||
    element instanceof HTMLSelectElement ||
    element instanceof HTMLTextAreaElement
    ? element.disabled
    : false;
}

function isTabbableRadio(element: HTMLInputElement) {
  if (element.type !== "radio" || !element.name) {
    return true;
  }

  const root = element.form ?? element.ownerDocument;
  const radioGroup = Array.from(
    root.querySelectorAll<HTMLInputElement>(
      `input[type="radio"][name="${CSS.escape(element.name)}"]:not([disabled])`,
    ),
  ).filter((candidate) => !isHiddenForTabScope(candidate));
  const checked = radioGroup.find((candidate) => candidate.checked);
  return checked ? checked === element : radioGroup[0] === element;
}

function isDomTabStop(element: HTMLElement) {
  if (isHiddenForTabScope(element) || isDisabledForTabScope(element)) {
    return false;
  }
  if (element instanceof HTMLInputElement && !isTabbableRadio(element)) {
    return false;
  }
  return element.tabIndex >= 0;
}

function elementDocumentOrder(
  first: HTMLElement | null,
  second: HTMLElement | null,
) {
  if (first && second && first !== second) {
    const position = first.compareDocumentPosition(second);
    if (position & Node.DOCUMENT_POSITION_FOLLOWING) {
      return -1;
    }
    if (position & Node.DOCUMENT_POSITION_PRECEDING) {
      return 1;
    }
  }
  return 0;
}

function compareTabStops(
  first: ResolvedStudyAppTabStop,
  second: ResolvedStudyAppTabStop,
) {
  const documentOrder = elementDocumentOrder(first.element, second.element);
  if (documentOrder !== 0) {
    return documentOrder;
  }
  if (first.order !== second.order) {
    return first.order - second.order;
  }
  return first.registeredAt - second.registeredAt;
}

function activeElementWithinStop(
  stop: ResolvedStudyAppTabStop,
  activeElement: Element | null,
) {
  return Boolean(
    stop.element &&
    activeElement instanceof HTMLElement &&
    (activeElement === stop.element || stop.element.contains(activeElement)),
  );
}

async function runFocusAction(stop: ResolvedStudyAppTabStop) {
  if (stop.focus) {
    const result = stop.focus();
    const resolved = result instanceof Promise ? await result : result;
    return resolved !== false;
  }

  const element = stop.element;
  if (
    !element ||
    isHiddenForTabScope(element) ||
    isDisabledForTabScope(element)
  ) {
    return false;
  }

  element.focus({ preventScroll: true });
  element.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  return (
    document.activeElement === element ||
    element.contains(document.activeElement)
  );
}

function collectDomTabStops(enabled: boolean) {
  if (!enabled) {
    return [];
  }
  const regions = Array.from(
    document.querySelectorAll<HTMLElement>(STUDY_APP_TAB_REGION_SELECTOR),
  );
  const seen = new Set<HTMLElement>();
  const stops: ResolvedStudyAppTabStop[] = [];

  for (const region of regions) {
    for (const element of Array.from(
      region.querySelectorAll<HTMLElement>(STUDY_APP_TAB_STOP_SELECTOR),
    )) {
      if (seen.has(element) || !isDomTabStop(element)) {
        continue;
      }
      seen.add(element);
      stops.push({
        element,
        id: element.dataset.studyAppTabStopId ?? `dom:${stops.length}`,
        order:
          Number.parseFloat(element.dataset.studyAppTabOrder ?? "") ||
          DEFAULT_REGISTERED_ORDER,
        registeredAt: stops.length,
      });
    }
  }

  return stops;
}

export function StudyAppTabScopeProvider({
  children,
  collectPageRegionStops = true,
  enabled = true,
  scopeId,
}: {
  children: ReactNode;
  collectPageRegionStops?: boolean;
  enabled?: boolean;
  scopeId: string;
}) {
  const registryRef = useRef(new Map<string, RegisteredStudyAppTabStop>());
  const initialFocusRef = useRef<
    (StudyAppTabInitialFocusRegistration & { registeredAt: number }) | null
  >(null);
  const registrationSequenceRef = useRef(0);

  const registerTabStop = useCallback(
    (registration: StudyAppTabStopRegistration) => {
      registrationSequenceRef.current += 1;
      const registeredAt = registrationSequenceRef.current;
      registryRef.current.set(registration.id, {
        ...registration,
        enabled: registration.enabled ?? true,
        registeredAt,
      });

      return () => {
        const current = registryRef.current.get(registration.id);
        if (current?.registeredAt === registeredAt) {
          registryRef.current.delete(registration.id);
        }
      };
    },
    [],
  );

  const registerInitialFocus = useCallback(
    (registration: StudyAppTabInitialFocusRegistration) => {
      registrationSequenceRef.current += 1;
      const registeredAt = registrationSequenceRef.current;
      initialFocusRef.current = {
        ...registration,
        enabled: registration.enabled ?? true,
        registeredAt,
      };

      return () => {
        if (initialFocusRef.current?.registeredAt === registeredAt) {
          initialFocusRef.current = null;
        }
      };
    },
    [],
  );

  const collectTabStops = useCallback(() => {
    const domStops = collectDomTabStops(collectPageRegionStops);
    const registeredStops = Array.from(registryRef.current.values())
      .filter((registration) => registration.enabled !== false)
      .map<ResolvedStudyAppTabStop>((registration) => ({
        element: registration.elementRef?.current ?? null,
        focus: registration.focus,
        id: registration.id,
        order: registration.order ?? DEFAULT_REGISTERED_ORDER,
        registeredAt: registration.registeredAt + domStops.length,
      }))
      .filter(
        (stop) => stop.focus || (stop.element && isDomTabStop(stop.element)),
      );

    const registeredElements = new Set(
      registeredStops
        .map((stop) => stop.element)
        .filter((element): element is HTMLElement => Boolean(element)),
    );
    const mergedStops = [
      ...domStops.filter(
        (stop) => !stop.element || !registeredElements.has(stop.element),
      ),
      ...registeredStops,
    ].sort(compareTabStops);

    return mergedStops;
  }, [collectPageRegionStops]);

  const focusStop = useCallback(
    async (
      stops: ResolvedStudyAppTabStop[],
      startIndex: number,
      step: number,
    ) => {
      for (let offset = 0; offset < stops.length; offset += 1) {
        const index =
          (startIndex + offset * step + stops.length) % stops.length;
        const stop = stops[index];
        if (!stop) {
          continue;
        }
        const focused = await runFocusAction(stop);
        if (focused) {
          return stop.id;
        }
      }
      return null;
    },
    [],
  );

  const focusFirst = useCallback(async () => {
    const stops = collectTabStops();
    if (stops.length === 0) {
      return null;
    }
    return focusStop(stops, 0, 1);
  }, [collectTabStops, focusStop]);

  const focusInitial = useCallback(async () => {
    const initialFocus = initialFocusRef.current;
    if (!initialFocus || initialFocus.enabled === false) {
      return false;
    }
    const result = initialFocus.focus();
    const resolved = result instanceof Promise ? await result : result;
    return resolved !== false;
  }, []);

  const focusAdjacentFromActive = useCallback(
    async (direction: StudyAppTabDirection) => {
      const stops = collectTabStops();
      if (stops.length === 0) {
        return null;
      }

      const activeElement = document.activeElement;
      const currentIndex = stops.findIndex((stop) =>
        activeElementWithinStop(stop, activeElement),
      );
      const step = direction === "previous" ? -1 : 1;
      const startIndex =
        currentIndex === -1
          ? direction === "previous"
            ? stops.length - 1
            : 0
          : currentIndex + step;
      return focusStop(stops, startIndex, step);
    },
    [collectTabStops, focusStop],
  );

  useEffect(() => {
    if (!enabled) {
      return undefined;
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      const direction =
        event.key === "Tab"
          ? event.shiftKey
            ? "previous"
            : "next"
          : arrowKeyDirection(event.key);
      if (!direction) {
        return;
      }

      const activeElement = document.activeElement;
      const isArrowNavigation = event.key !== "Tab";
      if (
        event.defaultPrevented ||
        event.altKey ||
        event.ctrlKey ||
        event.metaKey ||
        (isArrowNavigation && event.shiftKey) ||
        hasOpenModalDialog() ||
        (isArrowNavigation && shouldPreserveNativeArrowKeys(activeElement))
      ) {
        return;
      }

      const stops = collectTabStops();
      if (stops.length === 0) {
        return;
      }
      const currentIndex = stops.findIndex((stop) =>
        activeElementWithinStop(stop, activeElement),
      );

      if (isArrowNavigation && currentIndex === -1) {
        return;
      }

      event.preventDefault();
      event.stopPropagation();

      if (event.key === "Tab" && currentIndex === -1 && initialFocusRef.current) {
        void focusInitial().then((focused) => {
          if (!focused) {
            void focusStop(stops, 0, 1);
          }
        });
        return;
      }

      void focusAdjacentFromActive(direction);
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [
    collectTabStops,
    enabled,
    focusAdjacentFromActive,
    focusInitial,
    focusStop,
    scopeId,
  ]);

  const context = useMemo<StudyAppTabScopeContextValue>(
    () => ({
      focusAdjacentFromActive,
      focusFirst,
      registerInitialFocus,
      registerTabStop,
    }),
    [focusAdjacentFromActive, focusFirst, registerInitialFocus, registerTabStop],
  );

  return (
    <StudyAppTabScopeContext.Provider value={context}>
      {children}
    </StudyAppTabScopeContext.Provider>
  );
}

export function useOptionalStudyAppTabScope() {
  return useContext(StudyAppTabScopeContext);
}

export function useOptionalStudyAppTabStop({
  enabled = true,
  elementRef,
  focus,
  id,
  order,
}: StudyAppTabStopOptions) {
  const context = useOptionalStudyAppTabScope();

  useLayoutEffect(() => {
    if (!context || !enabled) {
      return undefined;
    }
    return context.registerTabStop({
      elementRef,
      enabled,
      focus,
      id,
      order,
    });
  }, [context, elementRef, enabled, focus, id, order]);

  return useMemo(
    () => ({
      focusProps: {},
    }),
    [],
  );
}

export function useOptionalStudyAppTabInitialFocus({
  enabled = true,
  focus,
}: StudyAppTabInitialFocusRegistration) {
  const context = useOptionalStudyAppTabScope();

  useLayoutEffect(() => {
    if (!context || !enabled) {
      return undefined;
    }
    return context.registerInitialFocus({
      enabled,
      focus,
    });
  }, [context, enabled, focus]);
}
