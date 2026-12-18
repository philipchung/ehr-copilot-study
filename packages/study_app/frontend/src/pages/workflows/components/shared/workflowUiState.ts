import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { localBrowserStorage, sessionBrowserStorage } from "../../../../browserStorage";
import type { WorkflowHeaderMode } from "../../../../components/common/PageScaffold";

type TaskDetailGlobalUiState = {
  adminDetailsDrawerOpen: boolean;
  helpOpen: boolean;
  workflowHeaderMode: WorkflowHeaderMode;
};

type TaskDetailEntityUiState = {
  planEntryDrawerExpanded: boolean;
  planReferenceDrawerExpanded: boolean;
};

type CaseWorkflowGlobalUiState = {
  adminDetailsDrawerOpen: boolean;
  helpOpen: boolean;
  workflowHeaderMode: WorkflowHeaderMode;
};

type CaseWorkflowEntityUiState = {
  editablePlanDrawerExpanded: boolean;
  referencePlanDrawerExpanded: boolean;
};

const TASK_DETAIL_GLOBAL_KEY = "study-app:workflow-ui:v1:task-detail:global";
const CASE_WORKFLOW_GLOBAL_KEY = "study-app:workflow-ui:v1:case-workflow:global";
const TASK_DETAIL_ENTITY_KEY_PREFIX = "study-app:workflow-ui:v1:task-detail:";
const CASE_WORKFLOW_ENTITY_KEY_PREFIX = "study-app:workflow-ui:v1:case-workflow:";
const WORKFLOW_UI_KEY_PREFIX = "study-app:workflow-ui:v1:";

const TASK_DETAIL_HELP_MIGRATION_KEY = "study-app:drawer:reviewer-task-help";
const TASK_DETAIL_ADMIN_DETAILS_MIGRATION_KEY = "study-app:drawer:task-admin-details";
const CASE_WORKFLOW_HELP_MIGRATION_KEY = "study-app:drawer:anes-a-help";
const CASE_WORKFLOW_ADMIN_DETAILS_MIGRATION_KEY = "study-app:drawer:case-admin-details";
const TASK_DETAIL_LEGACY_KEYS = [
  TASK_DETAIL_HELP_MIGRATION_KEY,
  TASK_DETAIL_ADMIN_DETAILS_MIGRATION_KEY,
];
const CASE_WORKFLOW_LEGACY_KEYS = [
  CASE_WORKFLOW_HELP_MIGRATION_KEY,
  CASE_WORKFLOW_ADMIN_DETAILS_MIGRATION_KEY,
];

const DEFAULT_WORKFLOW_HEADER_MODE: WorkflowHeaderMode = "expanded";

const DEFAULT_TASK_DETAIL_GLOBAL_STATE: TaskDetailGlobalUiState = {
  adminDetailsDrawerOpen: false,
  helpOpen: false,
  workflowHeaderMode: DEFAULT_WORKFLOW_HEADER_MODE,
};

const DEFAULT_TASK_DETAIL_ENTITY_STATE: TaskDetailEntityUiState = {
  planEntryDrawerExpanded: false,
  planReferenceDrawerExpanded: false,
};

const DEFAULT_CASE_WORKFLOW_GLOBAL_STATE: CaseWorkflowGlobalUiState = {
  adminDetailsDrawerOpen: false,
  helpOpen: false,
  workflowHeaderMode: DEFAULT_WORKFLOW_HEADER_MODE,
};

const DEFAULT_CASE_WORKFLOW_ENTITY_STATE: CaseWorkflowEntityUiState = {
  editablePlanDrawerExpanded: false,
  referencePlanDrawerExpanded: false,
};

function isWorkflowHeaderMode(value: unknown): value is WorkflowHeaderMode {
  return value === "expanded" || value === "collapsed" || value === "expanded-by-user";
}

function taskDetailEntityKey(taskId: string) {
  return `${TASK_DETAIL_ENTITY_KEY_PREFIX}${taskId}`;
}

function caseWorkflowEntityKey(caseId: string) {
  return `${CASE_WORKFLOW_ENTITY_KEY_PREFIX}${caseId}`;
}

function readLegacyBoolean(key: string) {
  return localBrowserStorage.getJson<boolean>(key) === true;
}

function clearLegacyKeys(keys: string[]) {
  for (const key of keys) {
    localBrowserStorage.remove(key);
  }
}

function sanitizeTaskDetailGlobalState(value: unknown): TaskDetailGlobalUiState {
  const candidate = value as Partial<TaskDetailGlobalUiState> | null;
  return {
    adminDetailsDrawerOpen: candidate?.adminDetailsDrawerOpen === true,
    helpOpen: candidate?.helpOpen === true,
    workflowHeaderMode: isWorkflowHeaderMode(candidate?.workflowHeaderMode)
      ? candidate.workflowHeaderMode
      : DEFAULT_TASK_DETAIL_GLOBAL_STATE.workflowHeaderMode,
  };
}

function sanitizeTaskDetailEntityState(value: unknown): TaskDetailEntityUiState {
  const candidate = value as Partial<TaskDetailEntityUiState> | null;
  return {
    planEntryDrawerExpanded: candidate?.planEntryDrawerExpanded === true,
    planReferenceDrawerExpanded: candidate?.planReferenceDrawerExpanded === true,
  };
}

function sanitizeCaseWorkflowGlobalState(value: unknown): CaseWorkflowGlobalUiState {
  const candidate = value as Partial<CaseWorkflowGlobalUiState> | null;
  return {
    adminDetailsDrawerOpen: candidate?.adminDetailsDrawerOpen === true,
    helpOpen: candidate?.helpOpen === true,
    workflowHeaderMode: isWorkflowHeaderMode(candidate?.workflowHeaderMode)
      ? candidate.workflowHeaderMode
      : DEFAULT_CASE_WORKFLOW_GLOBAL_STATE.workflowHeaderMode,
  };
}

function sanitizeCaseWorkflowEntityState(value: unknown): CaseWorkflowEntityUiState {
  const candidate = value as Partial<CaseWorkflowEntityUiState> | null;
  return {
    editablePlanDrawerExpanded: candidate?.editablePlanDrawerExpanded === true,
    referencePlanDrawerExpanded: candidate?.referencePlanDrawerExpanded === true,
  };
}

function readTaskDetailGlobalState() {
  const stored = sessionBrowserStorage.getJson<unknown>(TASK_DETAIL_GLOBAL_KEY);
  if (stored !== null) {
    return sanitizeTaskDetailGlobalState(stored);
  }
  return {
    ...DEFAULT_TASK_DETAIL_GLOBAL_STATE,
    helpOpen: readLegacyBoolean(TASK_DETAIL_HELP_MIGRATION_KEY),
    adminDetailsDrawerOpen: readLegacyBoolean(TASK_DETAIL_ADMIN_DETAILS_MIGRATION_KEY),
  };
}

function readTaskDetailEntityState(taskId: string) {
  const stored = sessionBrowserStorage.getJson<unknown>(taskDetailEntityKey(taskId));
  if (stored !== null) {
    return sanitizeTaskDetailEntityState(stored);
  }
  return DEFAULT_TASK_DETAIL_ENTITY_STATE;
}

function readCaseWorkflowGlobalState() {
  const stored = sessionBrowserStorage.getJson<unknown>(CASE_WORKFLOW_GLOBAL_KEY);
  if (stored !== null) {
    return sanitizeCaseWorkflowGlobalState(stored);
  }
  return {
    ...DEFAULT_CASE_WORKFLOW_GLOBAL_STATE,
    helpOpen: readLegacyBoolean(CASE_WORKFLOW_HELP_MIGRATION_KEY),
    adminDetailsDrawerOpen: readLegacyBoolean(CASE_WORKFLOW_ADMIN_DETAILS_MIGRATION_KEY),
  };
}

function readCaseWorkflowEntityState(caseId: string) {
  const stored = sessionBrowserStorage.getJson<unknown>(caseWorkflowEntityKey(caseId));
  if (stored !== null) {
    return sanitizeCaseWorkflowEntityState(stored);
  }
  return DEFAULT_CASE_WORKFLOW_ENTITY_STATE;
}

function useSessionStoredState<TValue>(
  storageKey: string,
  readState: (storageKey: string) => TValue,
) {
  const readStateRef = useRef(readState);
  readStateRef.current = readState;
  const [value, setValue] = useState<TValue>(() => readState(storageKey));

  useLayoutEffect(() => {
    setValue(readStateRef.current(storageKey));
  }, [storageKey]);

  useEffect(() => {
    sessionBrowserStorage.setJson(storageKey, value);
  }, [storageKey, value]);

  return [value, setValue] as const;
}

export function clearTaskDetailEntityUiState(taskId: string) {
  sessionBrowserStorage.remove(taskDetailEntityKey(taskId));
}

export function clearCaseWorkflowEntityUiState(caseId: string) {
  sessionBrowserStorage.remove(caseWorkflowEntityKey(caseId));
}

export function clearAllWorkflowUiState() {
  const keysToRemove = sessionBrowserStorage
    .keys()
    .filter((key) => key.startsWith(WORKFLOW_UI_KEY_PREFIX));
  for (const key of keysToRemove) {
    sessionBrowserStorage.remove(key);
  }
  clearLegacyKeys(TASK_DETAIL_LEGACY_KEYS);
  clearLegacyKeys(CASE_WORKFLOW_LEGACY_KEYS);
}

export function useTaskDetailUiState(taskId: string) {
  const [globalState, setGlobalState] = useSessionStoredState(
    TASK_DETAIL_GLOBAL_KEY,
    () => readTaskDetailGlobalState(),
  );
  const entityKey = taskDetailEntityKey(taskId);
  const [entityState, setEntityState] = useSessionStoredState(entityKey, () =>
    readTaskDetailEntityState(taskId),
  );

  useEffect(() => {
    clearLegacyKeys(TASK_DETAIL_LEGACY_KEYS);
  }, []);

  return {
    helpOpen: globalState.helpOpen,
    setHelpOpen: (next: boolean | ((current: boolean) => boolean)) =>
      setGlobalState((current) => ({
        ...current,
        helpOpen: typeof next === "function" ? next(current.helpOpen) : next,
      })),
    toggleHelpOpen: () =>
      setGlobalState((current) => ({ ...current, helpOpen: !current.helpOpen })),
    adminDetailsDrawerOpen: globalState.adminDetailsDrawerOpen,
    setAdminDetailsDrawerOpen: (next: boolean | ((current: boolean) => boolean)) =>
      setGlobalState((current) => ({
        ...current,
        adminDetailsDrawerOpen:
          typeof next === "function" ? next(current.adminDetailsDrawerOpen) : next,
      })),
    toggleAdminDetailsDrawer: () =>
      setGlobalState((current) => ({
        ...current,
        adminDetailsDrawerOpen: !current.adminDetailsDrawerOpen,
      })),
    workflowHeaderMode: globalState.workflowHeaderMode,
    setWorkflowHeaderMode: (
      next:
        | WorkflowHeaderMode
        | ((current: WorkflowHeaderMode) => WorkflowHeaderMode),
    ) =>
      setGlobalState((current) => ({
        ...current,
        workflowHeaderMode:
          typeof next === "function" ? next(current.workflowHeaderMode) : next,
      })),
    planEntryDrawerExpanded: entityState.planEntryDrawerExpanded,
    setPlanEntryDrawerExpanded: (next: boolean | ((current: boolean) => boolean)) =>
      setEntityState((current) => ({
        ...current,
        planEntryDrawerExpanded:
          typeof next === "function" ? next(current.planEntryDrawerExpanded) : next,
      })),
    planReferenceDrawerExpanded: entityState.planReferenceDrawerExpanded,
    setPlanReferenceDrawerExpanded: (next: boolean | ((current: boolean) => boolean)) =>
      setEntityState((current) => ({
        ...current,
        planReferenceDrawerExpanded:
          typeof next === "function" ? next(current.planReferenceDrawerExpanded) : next,
      })),
    clearEntityState: () => {
      clearTaskDetailEntityUiState(taskId);
      setEntityState(DEFAULT_TASK_DETAIL_ENTITY_STATE);
    },
    clearGlobalState: () => {
      sessionBrowserStorage.remove(TASK_DETAIL_GLOBAL_KEY);
      setGlobalState(DEFAULT_TASK_DETAIL_GLOBAL_STATE);
    },
  };
}

export function useCaseWorkflowUiState(caseId: string) {
  const [globalState, setGlobalState] = useSessionStoredState(
    CASE_WORKFLOW_GLOBAL_KEY,
    () => readCaseWorkflowGlobalState(),
  );
  const entityKey = caseWorkflowEntityKey(caseId);
  const [entityState, setEntityState] = useSessionStoredState(entityKey, () =>
    readCaseWorkflowEntityState(caseId),
  );

  useEffect(() => {
    clearLegacyKeys(CASE_WORKFLOW_LEGACY_KEYS);
  }, []);

  return {
    helpOpen: globalState.helpOpen,
    setHelpOpen: (next: boolean | ((current: boolean) => boolean)) =>
      setGlobalState((current) => ({
        ...current,
        helpOpen: typeof next === "function" ? next(current.helpOpen) : next,
      })),
    toggleHelpOpen: () =>
      setGlobalState((current) => ({ ...current, helpOpen: !current.helpOpen })),
    adminDetailsDrawerOpen: globalState.adminDetailsDrawerOpen,
    setAdminDetailsDrawerOpen: (next: boolean | ((current: boolean) => boolean)) =>
      setGlobalState((current) => ({
        ...current,
        adminDetailsDrawerOpen:
          typeof next === "function" ? next(current.adminDetailsDrawerOpen) : next,
      })),
    toggleAdminDetailsDrawer: () =>
      setGlobalState((current) => ({
        ...current,
        adminDetailsDrawerOpen: !current.adminDetailsDrawerOpen,
      })),
    workflowHeaderMode: globalState.workflowHeaderMode,
    setWorkflowHeaderMode: (
      next:
        | WorkflowHeaderMode
        | ((current: WorkflowHeaderMode) => WorkflowHeaderMode),
    ) =>
      setGlobalState((current) => ({
        ...current,
        workflowHeaderMode:
          typeof next === "function" ? next(current.workflowHeaderMode) : next,
      })),
    editablePlanDrawerExpanded: entityState.editablePlanDrawerExpanded,
    setEditablePlanDrawerExpanded: (next: boolean | ((current: boolean) => boolean)) =>
      setEntityState((current) => ({
        ...current,
        editablePlanDrawerExpanded:
          typeof next === "function" ? next(current.editablePlanDrawerExpanded) : next,
      })),
    referencePlanDrawerExpanded: entityState.referencePlanDrawerExpanded,
    setReferencePlanDrawerExpanded: (next: boolean | ((current: boolean) => boolean)) =>
      setEntityState((current) => ({
        ...current,
        referencePlanDrawerExpanded:
          typeof next === "function" ? next(current.referencePlanDrawerExpanded) : next,
      })),
    clearEntityState: () => {
      clearCaseWorkflowEntityUiState(caseId);
      setEntityState(DEFAULT_CASE_WORKFLOW_ENTITY_STATE);
    },
    clearGlobalState: () => {
      sessionBrowserStorage.remove(CASE_WORKFLOW_GLOBAL_KEY);
      setGlobalState(DEFAULT_CASE_WORKFLOW_GLOBAL_STATE);
    },
  };
}
