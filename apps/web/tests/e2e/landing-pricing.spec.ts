import { expect, test } from "@playwright/test";

test.describe("Public Landing Page, Pricing Funnel & Route Split E2E", () => {
  test("renders landing page proof tabs and pricing, routes into /studio and /studio?upgrade=pro, and verifies legal links", async ({
    page,
  }) => {
    const pageErrors: Error[] = [];
    page.on("pageerror", (err) => pageErrors.push(err));

    await page.goto("/");

    // Hero headline and interactive Pre-Flight Proof Card
    await expect(
      page.getByRole("heading", {
        level: 1,
        name: /Publish everywhere without surrendering creative control/i,
      })
    ).toBeVisible();

    const proofTabs = page.getByRole("tablist", { name: "Preview modes" });
    await expect(proofTabs).toBeVisible();
    await expect(page.getByText(/Verbatim Exact Lock/i)).toBeVisible();

    await proofTabs.getByRole("tab", { name: "Optimize" }).click();
    await expect(page.getByText(/1080×1920 · 42s · 9:16/)).toBeVisible();
    await expect(page.getByText(/containsSyntheticMedia: true/)).toBeVisible();

    await proofTabs.getByRole("tab", { name: "MCP Agent Call" }).click();
    await expect(page.getByText(/POST \/mcp HTTP\/1\.1/)).toBeVisible();

    // Pricing cards reflect backend tier limits verbatim
    const freeCard = page.getByTestId("pricing-card-free");
    const proCard = page.getByTestId("pricing-card-pro");
    const agencyCard = page.getByTestId("pricing-card-agency");
    await expect(freeCard).toContainText("$0");
    await expect(freeCard).toContainText("3 connected accounts");
    await expect(proCard).toContainText("$12");
    await expect(proCard).toContainText("25 connected accounts");
    await expect(agencyCard).toContainText("$39");
    await expect(agencyCard).toContainText("100 connected accounts");

    // FAQ & Legal footer links
    await expect(page.getByRole("heading", { name: "Frequently Asked Questions" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Privacy Policy" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Terms of Service" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Data Deletion" })).toBeVisible();

    // Start Free -> navigates cleanly into /studio
    await page.getByRole("link", { name: "Start Free in Studio" }).first().click();
    await expect(page).toHaveURL(/\/studio\?mode=signup/);
    await expect(page.getByRole("heading", { name: "Social Reach Engine" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Compose" })).toBeVisible();

    // Return to / and click Upgrade to Pro -> navigates to /studio?upgrade=pro and auto-opens Plan/BYOK modal
    await page.goto("/");
    await proCard.getByRole("link", { name: "Upgrade to Pro" }).click();
    const byokDialog = page.getByRole("dialog", { name: /AI Keys \(BYOK\) & Plan/i });
    await expect(byokDialog).toBeVisible({ timeout: 10000 });
    const proUpgradeCard = byokDialog.getByTestId("upgrade-plan-card-pro");
    await expect(proUpgradeCard).toBeVisible();
    await expect(proUpgradeCard).toContainText("Selected");
    await expect(proUpgradeCard).toContainText("$12");
    await expect(byokDialog).not.toContainText("NEXT_PUBLIC_PRO_CHECKOUT_URL");
    await byokDialog.getByRole("button", { name: "Close AI Keys settings" }).click();
    await expect(byokDialog).toBeHidden();

    // Studio brand header links cleanly back to /
    await expect(
      page.getByRole("link", { name: /Social Reach Engine/i }).first()
    ).toHaveAttribute("href", "/");

    // Branded 404 page provides navigation back to / and /studio
    await page.goto("/does-not-exist-qa-check");
    await expect(page.getByText(/404 · Page Not Found/i)).toBeVisible();
    await expect(page.getByRole("link", { name: "Back to Home" })).toHaveAttribute("href", "/");
    await expect(page.getByRole("link", { name: "Open Studio" })).toHaveAttribute("href", "/studio");

    // Verify legal pages link Back to Studio -> /studio and include TikTok disclosures
    await page.goto("/privacy");
    await expect(page.getByRole("link", { name: "Back to Studio" })).toHaveAttribute(
      "href",
      "/studio"
    );
    await expect(page.getByText(/TikTok Content Posting API/i)).toBeVisible();

    await page.goto("/terms");
    await expect(page.getByRole("link", { name: "Back to Studio" })).toHaveAttribute(
      "href",
      "/studio"
    );
    await expect(page.getByText(/TikTok/i)).toBeVisible();

    await page.goto("/data-deletion");
    await expect(page.getByRole("link", { name: "Back to Studio" })).toHaveAttribute(
      "href",
      "/studio"
    );
    await expect(page.getByText(/Open TikTok Settings/i)).toBeVisible();

    expect(pageErrors).toHaveLength(0);
  });
});
