import { expect, test, type Page } from "@playwright/test";

async function prepareReadyExactDraft(page: Page, copyText: string) {
  await page.getByRole("button", { name: "Compose" }).click();
  await page.getByRole("radio", { name: "Post Exact" }).click();
  await page.getByLabel("Post Copy").fill(copyText);
  await page.getByRole("button", { name: "Prepare Review Card" }).click();
  await expect(page.getByRole("heading", { name: "Pre-Flight Review" })).toBeVisible();

  // Text-only Instagram always raises a compatibility error on a fresh post; waiting for the button
  // guarantees the newly prepared review card has replaced any previous card before skipping Instagram.
  const skipIgBtn = page.getByRole("button", { name: "Skip Instagram" });
  await expect(skipIgBtn).toBeVisible({ timeout: 10000 });
  await skipIgBtn.click();
  await expect(skipIgBtn).toBeHidden();
}

test.describe("Visual Schedule Calendar & Batch Queue E2E", () => {
  test("batch schedule drafts with slot preview, reschedule +1 day, and move back to draft", async ({
    page,
  }) => {
    const stamp = Date.now();
    const draftTitleA = `AI Video Episode A ${stamp}`;
    const draftTitleB = `AI Video Episode B ${stamp}`;

    await page.goto("/studio");
    await expect(page.getByRole("heading", { name: "Social Reach Engine" })).toBeVisible();

    // Create 2 ready drafts in Exact Mode (deterministic, zero LLM latency)
    await prepareReadyExactDraft(page, draftTitleA);
    await prepareReadyExactDraft(page, draftTitleB);

    // Open Queue tab -> Calendar is active by default with explicit timezone badge
    await page.getByRole("button", { name: "Queue" }).click();
    await expect(page).toHaveURL(/\?tab=queue/);
    await expect(page.getByTestId("calendar-timezone-pill")).toBeVisible();

    const draftsTray = page.getByTestId("unscheduled-drafts-tray");
    await expect(draftsTray).toContainText(draftTitleA);
    await expect(draftsTray).toContainText(draftTitleB);

    // Launch Batch Schedule modal from Queue header
    await page.getByRole("button", { name: /^Batch Schedule/i }).first().click();
    const dialog = page.getByRole("dialog", { name: "Batch Queue Scheduler" });
    await expect(dialog).toBeVisible();

    // Isolate this batch to the 2 drafts created by this test so parallel E2E workers cannot collide
    const draftItems = dialog.locator("section").first().locator("ul").first().locator("li");
    const draftItemCount = await draftItems.count();
    for (let i = 0; i < draftItemCount; i += 1) {
      const item = draftItems.nth(i);
      const labelText = (await item.textContent()) ?? "";
      const isOurs = labelText.includes(draftTitleA) || labelText.includes(draftTitleB);
      const checkbox = item.locator('input[type="checkbox"]');
      if (!isOurs && (await checkbox.isChecked())) {
        await checkbox.uncheck();
      }
    }

    // Preview table must list both ready drafts with assigned local dates
    await dialog.getByLabel("Skip days that already have scheduled posts").uncheck();
    const previewRows = dialog.getByTestId("batch-preview-row");
    await expect(previewRows).toHaveCount(2);
    await expect(dialog).toContainText(draftTitleA);
    await expect(dialog).toContainText(draftTitleB);

    // Commit batch schedule atomically
    await dialog.getByRole("button", { name: "Schedule 2 Posts" }).click();
    await expect(dialog).toBeHidden();

    // Verify scheduled chips appear on Calendar (check both Month and Week views)
    const chipA = page.getByTestId("calendar-post-chip").filter({ hasText: draftTitleA }).first();
    await expect(chipA).toBeVisible();

    await page.getByRole("button", { name: "Week", exact: true }).click();
    await expect(page.locator('[data-testid^="calendar-day-"]')).toHaveCount(7);
    if (!(await chipA.isVisible())) {
      await page.getByRole("button", { name: "Next period" }).click();
    }
    await expect(chipA).toBeVisible();
    await page.getByRole("button", { name: "Month", exact: true }).click();
    await page.getByRole("button", { name: "Today", exact: true }).click();

    // Click chip A -> open Slot Inspector -> shift +1 day -> Save Reschedule
    await chipA.click();
    const inspector = page.getByTestId("calendar-slot-inspector");
    await expect(inspector).toBeVisible();
    await expect(inspector).toContainText(draftTitleA);

    const dateInput = inspector.getByLabel("Schedule date");
    const beforeDate = await dateInput.inputValue();
    await inspector.getByRole("button", { name: "+1 day" }).click();
    const afterDate = await dateInput.inputValue();
    expect(afterDate).not.toBe(beforeDate);

    await inspector.getByRole("button", { name: "Save Reschedule" }).click();
    await expect(page.getByText("Updated scheduled slot cleanly.")).toBeVisible();

    // Reload and verify rescheduled date persisted on the expected day cell
    await page.reload();
    await expect(page.getByTestId("calendar-timezone-pill")).toBeVisible();
    const movedDayCell = page.getByTestId(`calendar-day-${afterDate}`);
    if (!(await movedDayCell.isVisible())) {
      await page.getByRole("button", { name: "Next period" }).click();
    }
    await expect(movedDayCell).toContainText(draftTitleA);

    // Move back to Draft via two-step inline confirmation and verify persistence across reload
    await movedDayCell.getByTestId("calendar-post-chip").filter({ hasText: draftTitleA }).click();
    const inspectorAfterReload = page.getByTestId("calendar-slot-inspector");
    await inspectorAfterReload.getByRole("button", { name: "Move to Draft" }).click();
    await inspectorAfterReload.getByRole("button", { name: "Confirm move to draft" }).click();
    await expect(page.getByText("Moved post back to Drafts.")).toBeVisible();

    await page.reload();
    await expect(page.getByTestId("unscheduled-drafts-tray")).toContainText(draftTitleA);

    // Switch cleanly to List view and back to Calendar
    await page.getByRole("button", { name: "List", exact: true }).click();
    await expect(page.getByRole("group", { name: "Queue filter" })).toBeVisible();
    await page.getByRole("button", { name: "Calendar", exact: true }).click();
    await expect(page.getByTestId("calendar-timezone-pill")).toBeVisible();
  });
});
