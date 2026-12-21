import { expect, test } from "@playwright/test";

test.describe("Social Reach Studio critical & adversarial flows", () => {
  test("removes failed sign-in codes from the URL and displays safe recovery text", async ({ page }) => {
    const failure = "error=server_error&error_code=unexpected_failure&" +
      "error_description=Unable+to+exchange+external+code%3A+example-code";
    const callbacks = [
      `?${failure}&tab=queue`,
      `?tab=queue#${failure}`,
      `?tab=queue&${failure}#${failure}`,
    ];
    for (const callback of callbacks) {
      await page.goto("about:blank");
      await page.goto(`/studio${callback}`);
      await expect(page.getByRole("main").getByRole("alert")).toContainText(
        "Use your email and password"
      );
      await expect(page).toHaveURL(/\/studio\?tab=queue$/);
      await expect(page.locator("body")).not.toContainText("example-code");
    }
  });

  test("Exact Mode lock, IG compatibility skip fix, X Intent publish, and Analytics view", async ({
    page,
  }) => {
    await page.goto("/studio");

    await expect(page.getByRole("heading", { name: "Social Reach Engine" })).toBeVisible();
    await expect(page.getByText("Assisted Web Intent ($0)")).toBeVisible();

    // Switch explicitly to Post Exact mode
    await page.getByRole("radio", { name: "Post Exact" }).click();

    const exactText = "Zero-fluff release note: shipped Social Reach Studio end-to-end.";
    await page.getByLabel("Post Copy").fill(exactText);

    // Prepare Pre-Flight Review Card against live FastAPI backend
    await page.getByRole("button", { name: "Prepare Review Card" }).click();

    await expect(page.getByRole("heading", { name: "Pre-Flight Review" })).toBeVisible();
    await expect(page.getByText("Verbatim Exact Lock")).toBeVisible();

    // Instagram text-only error must appear inline with 1-click Skip button
    await expect(page.getByRole("button", { name: "Skip Instagram" })).toBeVisible();
    await expect(
      page.getByText(/Instagram requires at least one image or video/i).first()
    ).toBeVisible();

    // Expand LinkedIn single-platform tab -> copy must remain read-only under Exact Mode
    await page.getByRole("tab", { name: /LinkedIn/i }).click();
    const variantEditor = page.getByLabel("LinkedIn Copy");
    await expect(variantEditor).toHaveAttribute("readonly", "");
    await expect(variantEditor).toHaveValue(exactText);

    // Switch back to Unified Summary, skip Instagram via inline fix, skip LinkedIn, publish X Intent
    await page.getByRole("tab", { name: "Unified Summary" }).click();
    await page.getByRole("button", { name: "Skip Instagram" }).click();
    await expect(page.getByRole("button", { name: "Skip Instagram" })).toBeHidden();

    // Disable LinkedIn cleanly since test environment has no LinkedIn OAuth connected
    await page.getByRole("tab", { name: /LinkedIn/i }).click();
    await page.getByLabel("Publish to LinkedIn").uncheck();
    await expect(page.getByLabel("Publish to LinkedIn")).not.toBeChecked();

    await page.getByRole("tab", { name: "Unified Summary" }).click();
    await page.getByRole("button", { name: "Publish Now" }).click();

    await expect(page.getByRole("link", { name: "Open X Intent" })).toBeVisible();

    // Verify persistent Queue & History renders published X Intent + Open in Review
    await page.getByRole("button", { name: "Queue" }).click();
    await expect(page).toHaveURL(/\?tab=queue/);
    await expect(page.getByRole("heading", { name: "Distribution Queue & History" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Open X Intent" }).first()).toBeVisible();

    // Navigate to Analytics view & confirm URL query sync + table render
    await page.getByRole("button", { name: "Analytics" }).click();
    await expect(page).toHaveURL(/\?tab=analytics/);
    await expect(page.getByRole("heading", { name: "Closed-Loop Reach Performance" })).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Normalized Score" })).toBeVisible();
  });

  test("Optimize Mode single-platform override, fresh post state reset, and static OAuth route", async ({
    page,
  }) => {
    await page.goto("/studio");

    // Default Optimize Mode
    await page.getByLabel("Post Copy").fill("First technical benchmark post");
    await page.getByRole("button", { name: "Prepare Review Card" }).click();

    // Open LinkedIn tab: Save button disabled until user edits copy
    await expect(page.getByText("Pre-Flight Review Card ready.")).toBeVisible({ timeout: 15000 });
    await page.getByRole("tab", { name: /LinkedIn/i }).click();
    const saveBtn = page.getByRole("button", { name: "Save Platform Override" });
    await expect(saveBtn).toBeDisabled();

    const liEditor = page.getByLabel("LinkedIn Copy");
    await expect(liEditor).not.toHaveAttribute("readonly", "");
    await liEditor.fill("Edited LinkedIn-only hook override");
    await expect(saveBtn).toBeEnabled();
    await saveBtn.click();
    await expect(page.getByText("Updated LinkedIn override.")).toBeVisible();

    // Re-prepare a brand-new second post -> PreFlightReviewCard must NOT retain stale edits from Post #1
    await page.getByLabel("Post Copy").fill("Fresh second post copy");
    await page.getByRole("button", { name: "Prepare Review Card" }).click();
    await expect(page.getByText("Pre-Flight Review Card ready.")).toBeVisible({ timeout: 15000 });
    await page.getByRole("tab", { name: /LinkedIn/i }).click();
    await expect(page.getByLabel("LinkedIn Copy")).not.toHaveValue("Edited LinkedIn-only hook override");
    await expect(page.getByLabel("LinkedIn Copy")).not.toHaveValue("");

    // Static OAuth callback route must exist (no 404) and handle missing params cleanly
    await page.goto("/integrations/social/linkedin");
    await expect(page.getByRole("heading", { name: "Channel Connection — LinkedIn" })).toBeVisible();
    await expect(
      page.getByText("Missing authorization code or security state parameter.")
    ).toBeVisible();
    await page.getByRole("link", { name: "Return to Workbench" }).click();
    await expect(page).toHaveURL(/\/studio$/);
    await expect(page.getByRole("heading", { name: "Social Reach Engine" })).toBeVisible();
  });
});
