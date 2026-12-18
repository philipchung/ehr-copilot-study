import { expect, test } from "./fixtures";

import {
  cleanupPersistentStudyActors,
  closeStudyActors,
  createCaseAndOpenWorkflow,
  createPersistentStudyActor,
  createStudyActor,
  expireCurrentAuthSession,
  getActivePhase1Block,
  getCaseSummary,
  getTaskContext,
  type PersistentStudyActorSession,
} from "./studySimUtils";
import { ensurePlanDrawerExpanded, login, resetE2EDatabase } from "./testUtils";
import {
  countDurableWorkflowSyncBatches,
  expectEditableWorkflowAfterLeaseRecovery,
  expectServerSynced,
  localSyncAttentionDialog,
  syncLocalDraftKeepingLocalCopy,
  waitForNoBlockingWorkflowModal,
} from "./workflowChaosUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(180_000);

test.beforeEach(() => {
  resetE2EDatabase();
});

test("Anes-A rater draft survives auth expiry and re-login without blocking modals", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  let rater: PersistentStudyActorSession | null = null;

  try {
    rater = await createPersistentStudyActor(browser, "rater-a", {
      deviceLabel: "anes-a-auth-draft",
    });
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(rater.page, {
      block,
      mrn: "AUTH-DRAFT-001",
      procedureName: "Auth boundary draft recovery",
    });
    const caseSummary = await getCaseSummary(admin.page, caseId);
    if (!caseSummary.anes_a_workflow_task_id) {
      throw new Error(`Case ${caseId} is missing an Anes-A workflow task id.`);
    }
    const taskId = caseSummary.anes_a_workflow_task_id;
    const workflowUrl = new URL(rater.page.url());
    workflowUrl.searchParams.set("view", "manual_chart_review");

    await ensurePlanDrawerExpanded(rater.page, { textareaTestId: "initial-plan-textarea" });
    const patientInfoTextarea = rater.page.getByTestId("section-editor-textarea-patient_info");
    const initialPlanTextarea = rater.page.getByTestId("initial-plan-textarea");
    await expect(patientInfoTextarea).toBeEditable();
    await expect(initialPlanTextarea).toBeEditable();

    const patientInfoDraft = `Local Anes-A chart review typed after auth expiry for ${caseId}`;
    const planDraft = `Local Anes-A plan typed after auth expiry for ${caseId}`;
    await expireCurrentAuthSession(rater.page);
    await patientInfoTextarea.fill(patientInfoDraft);
    await initialPlanTextarea.fill(planDraft);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(rater!.page, { kind: "draft", taskId }), {
        timeout: 15_000,
      })
      .toBeGreaterThan(0);

    await login(rater.page, "rater-a", "rater-a-pass");
    await rater.page.goto(workflowUrl.toString(), { waitUntil: "domcontentloaded" });
    await ensurePlanDrawerExpanded(rater.page, { textareaTestId: "initial-plan-textarea" });

    await expect(localSyncAttentionDialog(rater.page)).toHaveCount(0);
    await waitForNoBlockingWorkflowModal(rater.page);
    await expectEditableWorkflowAfterLeaseRecovery(rater.page, patientInfoTextarea);
    await ensurePlanDrawerExpanded(rater.page, { textareaTestId: "initial-plan-textarea" });
    await expect(patientInfoTextarea).toHaveValue(patientInfoDraft);
    await expect(initialPlanTextarea).toHaveValue(planDraft);

    await syncLocalDraftKeepingLocalCopy(rater.page);
    await expectServerSynced(rater.page, 20_000);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(rater!.page, { kind: "draft", taskId }), {
        timeout: 20_000,
      })
      .toBe(0);
    await expect(localSyncAttentionDialog(rater.page)).toHaveCount(0);
    await waitForNoBlockingWorkflowModal(rater.page);

    const taskContext = await getTaskContext(admin.page, taskId);
    expect(JSON.stringify(taskContext.draft?.form_json ?? {})).toContain(patientInfoDraft);
    expect(taskContext.draft?.plan_text).toBe(planDraft);
  } finally {
    if (rater) {
      await cleanupPersistentStudyActors(rater);
    }
    await closeStudyActors(admin);
  }
});
