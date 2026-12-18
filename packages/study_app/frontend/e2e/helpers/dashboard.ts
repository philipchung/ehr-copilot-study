import { expect, type Page } from "@playwright/test";

export type DashboardTaskRef = {
  blockId: string;
  blockLabel: string;
  caseDisplayName: string;
  caseId: string;
  completed: boolean;
  role: "A" | "B" | "C" | "D";
  status: string;
  taskId: string;
  taskStep: string;
};

type RaterDashboardPayload = {
  blocks?: Array<{ display_label: string; id: string }>;
  completed_tasks?: Array<DashboardTaskPayload>;
  pending_tasks?: Array<DashboardTaskPayload>;
};

type DashboardTaskPayload = {
  case_display_name: string;
  case_id: string;
  role: "A" | "B" | "C" | "D";
  status: string;
  task_id: string;
  task_step: string;
};

export async function fetchDashboard(page: Page, blockId?: string | null) {
  return page.evaluate(async (selectedBlockId) => {
    const url = new URL("/api/me/dashboard", window.location.origin);
    if (selectedBlockId) {
      url.searchParams.set("block_id", selectedBlockId);
    }
    const response = await fetch(url.toString(), { credentials: "include" });
    if (!response.ok) {
      throw new Error(`Dashboard fetch failed: ${response.status} ${await response.text()}`);
    }
    return (await response.json()) as RaterDashboardPayload;
  }, blockId ?? null);
}

export async function listDashboardTasks(page: Page) {
  const initialPayload = await fetchDashboard(page);
  const blocks = initialPayload.blocks ?? [];
  const payloads = blocks.length
    ? await Promise.all(blocks.map(async (block) => ({ block, payload: await fetchDashboard(page, block.id) })))
    : [{ block: null, payload: initialPayload }];

  const tasks: DashboardTaskRef[] = [];
  for (const { block, payload } of payloads) {
    const blockId = block?.id ?? payload.blocks?.find((candidate) => candidate.id)?.id ?? "";
    const blockLabel = block?.display_label ?? "Selected block";
    const appendTasks = (items: DashboardTaskPayload[] | undefined, completed: boolean) => {
      for (const task of items ?? []) {
        tasks.push({
          blockId,
          blockLabel,
          caseDisplayName: task.case_display_name,
          caseId: task.case_id,
          completed,
          role: task.role,
          status: task.status,
          taskId: task.task_id,
          taskStep: task.task_step,
        });
      }
    };
    appendTasks(payload.pending_tasks, false);
    appendTasks(payload.completed_tasks, true);
  }
  return tasks;
}

export async function findDashboardTask(
  page: Page,
  args: {
    caseId?: string;
    completed?: boolean;
    role?: "A" | "B" | "C" | "D";
    status?: string | RegExp;
    taskStep?: string | RegExp;
  },
) {
  const tasks = await listDashboardTasks(page);
  const match = tasks.find((task) => {
    if (args.caseId && task.caseId !== args.caseId) {
      return false;
    }
    if (args.completed !== undefined && task.completed !== args.completed) {
      return false;
    }
    if (args.role && task.role !== args.role) {
      return false;
    }
    if (args.status) {
      const statusMatches =
        typeof args.status === "string" ? task.status === args.status : args.status.test(task.status);
      if (!statusMatches) {
        return false;
      }
    }
    if (args.taskStep) {
      const stepMatches =
        typeof args.taskStep === "string" ? task.taskStep === args.taskStep : args.taskStep.test(task.taskStep);
      if (!stepMatches) {
        return false;
      }
    }
    return true;
  });
  if (!match) {
    throw new Error(
      `Unable to find dashboard task matching ${JSON.stringify({
        caseId: args.caseId,
        completed: args.completed,
        role: args.role,
        status: args.status?.toString(),
        taskStep: args.taskStep?.toString(),
      })}. Available tasks: ${JSON.stringify(tasks)}`,
    );
  }
  return match;
}

export async function openDashboardTask(page: Page, task: DashboardTaskRef) {
  if (task.role === "A") {
    await page.goto(`/cases/${task.caseId}`);
  } else {
    await page.goto(`/tasks/${task.taskId}`);
  }
}

export async function ensureDashboard(page: Page) {
  await page.context().setOffline(false);
  const currentPath = new URL(page.url()).pathname;
  if (currentPath !== "/") {
    await page.goto("/");
  }
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible({
    timeout: 20_000,
  });
}

export async function ensureDashboardAfterWorkflowSubmit(page: Page) {
  const dashboardHeading = page.getByRole("heading", {
    name: "Task Dashboard",
    exact: true,
  });
  const backToDashboard = page.getByRole("link", {
    name: "Back to Task Dashboard",
  });

  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    if (await dashboardHeading.isVisible().catch(() => false)) {
      return;
    }
    if (await backToDashboard.isVisible().catch(() => false)) {
      await backToDashboard.click({ timeout: 5_000 }).catch(async () => {
        if (await dashboardHeading.isVisible().catch(() => false)) {
          return;
        }
        await page.goto("/");
      });
      await expect(dashboardHeading).toBeVisible({ timeout: 20_000 });
      return;
    }
    await page.waitForTimeout(250);
  }

  await expect(dashboardHeading).toBeVisible({ timeout: 20_000 });
}
