import { expect, test } from "@playwright/test";

test.describe("TikTok Draft Inbox & Short-Form Video Packaging E2E", () => {
  test("changing attachments closes the old review and keeps only the selected video", async ({ page }) => {
    await page.goto("/studio");
    await page.getByRole("radio", { name: "Post Exact" }).click();
    await page.getByLabel("Post Copy").fill("Attachment selection test");
    await page.getByRole("group", { name: "Target channels" })
      .getByRole("button", { name: "YouTube" }).click();
    await page.getByLabel("YouTube Video Title").fill("Attachment test");

    const prepare = page.getByRole("button", { name: /Prepare Review Card/ });
    const review = page.getByRole("region", { name: "Pre-Flight Review" });
    const attach = async (name: string) => {
      await page.locator("#media-file-input").setInputFiles({
        name,
        mimeType: "video/mp4",
        buffer: Buffer.from("00000018667479706d703432000000006d70343269736f6d", "hex"),
      });
      await expect(page.getByRole("button", { name: `Remove ${name} from composer` })).toBeEnabled();
    };

    await attach("keep.mp4");
    await prepare.click();
    await expect(review).toBeVisible();
    await attach("extra.mp4");
    await expect(review).toHaveCount(0);
    const request = page.waitForRequest("**/v1/posts/prepare");
    await prepare.click();
    const originalIds = (await request).postDataJSON().media_asset_ids;
    expect(originalIds).toHaveLength(2);
    await expect(review).toContainText("YouTube requires exactly one video attachment");
    await page.getByRole("button", { name: "Remove extra.mp4 from composer" }).click();
    await expect(review).toHaveCount(0);
    await expect(page.getByLabel("Post Copy")).toHaveValue("Attachment selection test");
    const updated = page.waitForRequest("**/v1/posts/prepare");
    await prepare.click();
    expect((await updated).postDataJSON().media_asset_ids).toEqual([originalIds[0]]);
    await expect(review).toBeVisible();
    await expect(review).not.toContainText("YouTube requires exactly one video attachment");
  });

  test("upload video, verify packaging readout, prepare TikTok/YouTube/Reels in Exact Mode, save Reels frame offset, and verify static TikTok OAuth route", async ({
    page,
  }) => {
    await page.goto("/studio");
    await expect(page.getByRole("heading", { name: "Social Reach Engine" })).toBeVisible();
    await expect(page.getByRole("button", { name: "MCP & Keys" })).toBeEnabled();

    // Verify TikTok channel button is present in Connected Channels strip
    await expect(page.getByRole("button", { name: /Connect TikTok/i })).toBeVisible();

    // Select Exact Mode so copy stays verbatim
    await page.getByRole("radio", { name: "Post Exact" }).click();

    // Upload a synthetic MP4 file directly through local storage presign -> PUT -> complete
    const mp4Bytes = Buffer.from("00000018667479706d703432000000006d70343269736f6d", "hex");
    await page.locator("#media-file-input").setInputFiles({
      name: "ai-short-demo.mp4",
      mimeType: "video/mp4",
      buffer: mp4Bytes,
    });

    // Short-Form Packaging Panel renders progressively once a video asset is attached
    const packagingPanel = page.getByTestId("short-form-packaging-panel");
    await expect(packagingPanel).toBeVisible({ timeout: 10000 });
    await expect(packagingPanel).toContainText("Short-Form Video Packaging");
    await expect(packagingPanel).toContainText("TikTok");
    await expect(packagingPanel).toContainText("IG Reels");

    // Enable TikTok & YouTube in Target channels (Instagram is already enabled by default)
    const targetGroup = page.getByRole("group", { name: "Target channels" });
    await targetGroup.getByRole("button", { name: "TikTok" }).click();
    await targetGroup.getByRole("button", { name: "YouTube" }).click();

    const exactCaption = "AI video #1 — shipped across TikTok Draft Inbox, Shorts & Reels.";
    await page.getByLabel("Post Copy").fill(exactCaption);
    await page.getByLabel("YouTube Video Title").fill("AI Short #1");
    await page.getByLabel("Label AI media").check();

    await page.getByRole("button", { name: "Prepare Review Card" }).click();
    await expect(page.getByRole("heading", { name: "Pre-Flight Review" })).toBeVisible();

    // Verify TikTok Draft Inbox guidance renders in Pre-Flight Review
    await expect(page.getByText(/TikTok Draft Inbox/i).first()).toBeVisible();

    // Open Instagram tab -> verify VariantPackagingControls renders and saves Frame Offset in Exact Mode
    await page.getByRole("tab", { name: /Instagram/i }).click();
    const controls = page.getByTestId("variant-packaging-controls");
    await expect(controls).toBeVisible();
    await expect(controls).toContainText("Instagram Reels Cover Frame");

    const offsetInput = controls.getByLabel("Frame Offset (sec)");
    await offsetInput.fill("2.5");
    await controls.getByRole("button", { name: "Save Offset" }).click();
    await expect(controls).toContainText("Offset 2.5s");

    // Exact Mode copy must remain untouched after saving Reels cover offset
    await expect(page.getByLabel("Instagram Copy")).toHaveValue(exactCaption);

    // Open YouTube tab -> verify cover/captions packaging panel renders
    await page.getByRole("tab", { name: /YouTube/i }).click();
    await expect(page.getByTestId("variant-packaging-controls")).toContainText(
      "YouTube Shorts Cover & Captions"
    );

    // Verify statically exported /integrations/social/tiktok callback route renders cleanly (no 404)
    await page.goto("/integrations/social/tiktok");
    await expect(page.locator("body")).not.toContainText("404");
  });
});
