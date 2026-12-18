import type { ReactNode } from "react";

import { SidebarPortal } from "../../../../components/SidebarPortal";
import {
  PageLayout,
  type HeaderBadge,
  type WorkflowCompactHeader,
  type WorkflowHeaderControl,
} from "../../../../components/common/PageScaffold";
import { LocalSyncAttentionModal } from "../../../../components/workflows/LocalSyncAttentionModal";
import type {
  LocalSyncConnectivityDiagnostics,
  LocalSyncSupportReportContext,
} from "../../../../components/workflows/LocalSyncAttentionModal";
import { PlanLockConfirmationModal } from "../../../../components/workflows/PlanLockConfirmationModal";
import { UnsavedChangesModal } from "../../../../components/workflows/UnsavedChangesModal";
import { WorkflowActionBlockerNotice } from "../../../../components/workflows/WorkflowActionBlockerNotice";
import { ConflictResolutionModal } from "../ConflictResolutionModal";
import type { LocalSyncAttentionState, WorkflowActionBlocker } from "./workflowActionAvailability";
import type { DraftState } from "../workflowTypes";

type DraftConflictState = {
  localDraft: DraftState;
  serverDraft: DraftState;
  onKeepMine: () => void;
  onUseServer: () => void;
};

type PlanLockState = {
  cancelLabel?: string;
  confirmLabel?: string;
  confirmationPrompt?: string | null;
  message: string;
  onCancel: () => void;
  onConfirm: () => void | Promise<void>;
  open: boolean;
  pending: boolean;
  pendingConfirmLabel?: string;
  title?: string;
};

type UnsavedChangesGuardState = {
  isBlocked: boolean;
  proceed?: () => void;
  reset?: () => void;
};

export function WorkflowCoordinatorShell(props: {
  adminDetailsDrawer?: ReactNode;
  badgePlacement?: "above-title" | "subtitle-inline";
  badges?: Array<string | HeaderBadge>;
  bodyContent: ReactNode;
  breadcrumbs?: Array<{ href?: string; label: string }>;
  description?: string;
  draftConflict?: DraftConflictState | null;
  footerContent?: ReactNode;
  headerActions?: ReactNode;
  headerActionsPlacement?: "corner" | "inline";
  helpDrawer?: ReactNode;
  localSyncAttention?: {
    connectivity?: LocalSyncConnectivityDiagnostics | null;
    diagnosticId: string;
    onDismiss: () => void;
    reportContext?: LocalSyncSupportReportContext | null;
    state: LocalSyncAttentionState;
  } | null;
  modalContent?: ReactNode;
  onClearPendingModeSwitch: () => void;
  planLock?: PlanLockState | null;
  preserveBoundedScrollOnMobile?: boolean;
  scrollResetKey?: string;
  sidebarContent?: ReactNode;
  stickyHeaderContent?: ReactNode;
  title: string;
  topStatusRail?: ReactNode;
  unsavedChangesGuard: UnsavedChangesGuardState;
  workflowActionBlocker?: {
    blocker: WorkflowActionBlocker;
    onDismiss: () => void;
  } | null;
  workflowCompactHeader?: WorkflowCompactHeader;
  workflowHeaderControl?: WorkflowHeaderControl;
}) {
  const ownedModal = props.draftConflict ? (
    <ConflictResolutionModal
      localDraft={props.draftConflict.localDraft}
      serverDraft={props.draftConflict.serverDraft}
      onKeepMine={props.draftConflict.onKeepMine}
      onUseServer={props.draftConflict.onUseServer}
    />
  ) : props.unsavedChangesGuard.isBlocked ? (
    <UnsavedChangesModal
      onStay={() => {
        props.onClearPendingModeSwitch();
        props.unsavedChangesGuard.reset?.();
      }}
      onLeave={() => props.unsavedChangesGuard.proceed?.()}
    />
  ) : props.workflowActionBlocker ? (
    <WorkflowActionBlockerNotice
      mode="dialog"
      blocker={props.workflowActionBlocker.blocker}
      onDismiss={props.workflowActionBlocker.onDismiss}
    />
  ) : props.planLock?.open ? (
    <PlanLockConfirmationModal
      cancelLabel={props.planLock.cancelLabel}
      confirmLabel={props.planLock.confirmLabel}
      confirmationPrompt={props.planLock.confirmationPrompt}
      message={props.planLock.message}
      pending={props.planLock.pending}
      pendingConfirmLabel={props.planLock.pendingConfirmLabel}
      title={props.planLock.title}
      onCancel={props.planLock.onCancel}
      onConfirm={props.planLock.onConfirm}
    />
  ) : props.localSyncAttention ? (
    <LocalSyncAttentionModal
      connectivity={props.localSyncAttention.connectivity}
      diagnosticId={props.localSyncAttention.diagnosticId}
      reportContext={props.localSyncAttention.reportContext}
      state={props.localSyncAttention.state}
      onDismiss={props.localSyncAttention.onDismiss}
    />
  ) : (
    props.modalContent
  );

  return (
    <>
      {props.topStatusRail}
      <PageLayout
        title={props.title}
        description={props.description}
        scrollResetKey={props.scrollResetKey}
        badgePlacement={props.badgePlacement}
        badges={props.badges}
        breadcrumbs={props.breadcrumbs}
        headerActionsPlacement={props.headerActionsPlacement}
        headerActions={props.headerActions}
        stickyHeaderContent={props.stickyHeaderContent}
        workflowCompactHeader={props.workflowCompactHeader}
        workflowHeaderControl={props.workflowHeaderControl}
        wide
        drawerInset
        boundedScroll
        preserveBoundedScrollOnMobile={props.preserveBoundedScrollOnMobile}
        footerContent={props.footerContent}
      >
        {ownedModal}
        {props.sidebarContent ? <SidebarPortal>{props.sidebarContent}</SidebarPortal> : null}
        <div data-workflow-main-content="true">
          <div data-workflow-tab-entry="true" tabIndex={-1}>
            {props.bodyContent}
          </div>
        </div>
        {props.adminDetailsDrawer}
      </PageLayout>
      {props.helpDrawer}
    </>
  );
}
