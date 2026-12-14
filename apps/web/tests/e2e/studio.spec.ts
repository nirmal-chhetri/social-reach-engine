import { expect, test } from "@playwright/test";

test.describe("Social Reach Studio critical workflow", () => {
  test("Exact Mode lock, IG compatibility skip fix, X Intent publish, and Analytics view", async ({
    page,
  }) => {
    await page.goto("/");

    await expect(page.getByRole("heading", { name: "Social Reach Engine" })).toBeVisible();
    await expect(page.getByText("X: Assisted Web Intent ($0)")).toBeVisible();

    // Switch explicitly to Post Exact mode
    await page.getByRole("radio", { name: "Post Exact" }).click();

    const exactText = "Zero-fluff release note: shipped Social Reach Studio end-to-end.";
    await page.getByLabel("Post Copy").fill(exactText);

    // Prepare Pre-Flight Review Card against live FastAPI backend
    await page.getByRole("button", { name: "Prepare Review Card" }).click();

    await expect(page.getByRole("heading", { name: "Pre-Flight Review" })).toBeVisible();
    await expect(page.getByText("Verbatim Exact Lock")).toBeVisible();

    // Instagram text-only error must appear inline with 1-click Skip button
    await expect(page.getByText(/Instagram requires at least one image or video/i)).toBeVisible();

    // Expand LinkedIn single-platform tab -> copy must remain read-only under Exact Mode
    await page.getByRole("tab", { name: /LinkedIn/i }).click();
    const variantEditor = page.getByLabel("LinkedIn Copy");
    await expect(variantEditor).toHaveAttribute("readonly", "");
    await expect(variantEditor).toHaveValue(exactText);

    // Switch back to Unified Summary, skip Instagram via inline fix, skip LinkedIn (no OAuth linked yet), publish X Intent
    await page.getByRole("tab", { name: "Unified Summary" }).click();
    await page.getByRole("button", { name: "Skip Instagram" }).click();
    await expect(page.getByText(/Instagram requires at least one/i)).toBeHidden();

    // Disable LinkedIn cleanly since test environment has no LinkedIn OAuth connected
    await page.getByRole("tab", { name: /LinkedIn/i }).click();
    await page.getByLabel("Publish to LinkedIn").uncheck();
    await expect(page.getByLabel("Publish to LinkedIn")).not.toBeChecked();

    await page.getByRole("tab", { name: "Unified Summary" }).click();
    await page.getByRole("button", { name: "Publish Now" }).click();

    await expect(page.getByRole("link", { name: "Open X Intent" })).toBeVisible();

    // Navigate to Analytics view & confirm URL query sync + table render
    await page.getByRole("button", { name: "Analytics" }).click();
    await expect(page).toHaveURL(/\?tab=analytics/);
    await expect(page.getByRole("heading", { name: "Closed-Loop Reach Performance" })).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Normalized Score" })).toBeVisible();
  });
});
