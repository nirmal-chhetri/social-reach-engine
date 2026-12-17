import { expect, test } from "@playwright/test";

test.describe("MCP Server & API Keys UI flow", () => {
  test("mint scoped key, verify zero storage leaks, validate client JSON snippets, and revoke", async ({
    page,
  }) => {
    await page.goto("/studio");

    const openBtn = page.getByRole("button", { name: "MCP & Keys" });
    await expect(openBtn).toBeVisible();
    await expect(openBtn).toBeEnabled();
    await openBtn.click();

    const dialog = page.getByRole("dialog", { name: "MCP Server & API Keys" });
    await expect(dialog).toBeVisible();

    // Verify safe default scopes: read locked on, draft on, publish off
    const readCheckbox = dialog.getByRole("checkbox", { name: /^read\b/i });
    const draftCheckbox = dialog.getByRole("checkbox", { name: /^draft\b/i });
    const publishCheckbox = dialog.getByRole("checkbox", { name: /^publish\b/i });

    await expect(readCheckbox).toBeChecked();
    await expect(readCheckbox).toBeDisabled();
    await expect(draftCheckbox).toBeChecked();
    await expect(publishCheckbox).not.toBeChecked();

    // Toggling publish shows explicit elevated-permission warning
    await publishCheckbox.check();
    await expect(dialog.getByText("Elevated live publishing permission")).toBeVisible();
    await publishCheckbox.uncheck();
    await expect(dialog.getByText("Elevated live publishing permission")).toBeHidden();

    // Mint a fresh draft-only key
    const keyLabel = `AI Video Pipeline ${Date.now()}`;
    await dialog.getByLabel("Key name").fill(keyLabel);
    await dialog.getByRole("button", { name: "Create API Key" }).click();

    const revealedCode = dialog.getByTestId("newly-minted-api-key");
    await expect(revealedCode).toBeVisible();
    const rawKey = (await revealedCode.textContent())?.trim() ?? "";
    expect(rawKey.startsWith("sre_mcp_")).toBe(true);
    expect(rawKey.length).toBeGreaterThanOrEqual(24);

    // Security check: raw API key must NEVER be persisted to browser storage
    const storageDump = await page.evaluate(() => ({
      local: JSON.stringify(window.localStorage),
      session: JSON.stringify(window.sessionStorage),
    }));
    expect(storageDump.local).not.toContain("sre_mcp_");
    expect(storageDump.session).not.toContain("sre_mcp_");

    // Screen-share safety default: snippet keeps placeholder until explicitly opted in
    const embedToggle = dialog.getByLabel("Include newly created key");
    await expect(embedToggle).not.toBeChecked();

    const snippetBlock = dialog.getByTestId("mcp-snippet-code");

    // 1. Antigravity Remote HTTP JSON uses "serverUrl"
    const antigravityRemoteText = (await snippetBlock.textContent()) ?? "";
    expect(antigravityRemoteText).not.toContain(rawKey);
    const antigravityRemoteJson = JSON.parse(antigravityRemoteText) as {
      mcpServers: { "social-reach-engine": { serverUrl: string; headers: { Authorization: string } } };
    };
    expect(antigravityRemoteJson.mcpServers["social-reach-engine"].serverUrl).toMatch(/\/mcp$/);
    expect(antigravityRemoteJson.mcpServers["social-reach-engine"].headers.Authorization).toContain(
      "YOUR_SRE_MCP_API_KEY"
    );

    // Opt-in embedding injects live key cleanly into JSON
    await embedToggle.check();
    const embeddedJson = JSON.parse((await snippetBlock.textContent()) ?? "") as {
      mcpServers: { "social-reach-engine": { headers: { Authorization: string } } };
    };
    expect(embeddedJson.mcpServers["social-reach-engine"].headers.Authorization).toBe(
      `Bearer ${rawKey}`
    );

    // 2. Cursor Remote HTTP JSON uses "url"
    await dialog.getByRole("tab", { name: "Cursor" }).click();
    const cursorJson = JSON.parse((await snippetBlock.textContent()) ?? "") as {
      mcpServers: { "social-reach-engine": { url: string; headers: { Authorization: string } } };
    };
    expect(cursorJson.mcpServers["social-reach-engine"].url).toMatch(/\/mcp$/);
    expect(cursorJson.mcpServers["social-reach-engine"].headers.Authorization).toBe(
      `Bearer ${rawKey}`
    );

    // 3. Claude Desktop Remote HTTP uses npx mcp-remote
    await dialog.getByRole("tab", { name: "Claude Desktop" }).click();
    const claudeRemoteJson = JSON.parse((await snippetBlock.textContent()) ?? "") as {
      mcpServers: { "social-reach-engine": { command: string; args: string[] } };
    };
    expect(claudeRemoteJson.mcpServers["social-reach-engine"].command).toBe("npx");
    expect(claudeRemoteJson.mcpServers["social-reach-engine"].args).toContain("mcp-remote");

    // 4. Local stdio mode runs sre.mcp.cli with PYTHONPATH=apps/api/src
    await dialog.getByRole("button", { name: "Local stdio" }).click();
    const localStdioJson = JSON.parse((await snippetBlock.textContent()) ?? "") as {
      mcpServers: {
        "social-reach-engine": { command: string; args: string[]; env: Record<string, string> };
      };
    };
    expect(localStdioJson.mcpServers["social-reach-engine"].command).toBe("uv");
    expect(localStdioJson.mcpServers["social-reach-engine"].args).toContain("sre.mcp.cli");
    expect(localStdioJson.mcpServers["social-reach-engine"].env.PYTHONPATH).toBe("apps/api/src");
    expect(localStdioJson.mcpServers["social-reach-engine"].env.SRE_MCP_API_KEY).toBe(rawKey);

    // Closing and reopening permanently clears the one-time raw secret while keeping row metadata
    await dialog.getByRole("button", { name: "Close MCP and API keys" }).click();
    await expect(dialog).toBeHidden();

    await openBtn.click();
    await expect(dialog).toBeVisible();
    await expect(dialog.getByTestId("newly-minted-api-key")).toBeHidden();

    const createdRow = dialog
      .getByTestId("mcp-api-key-row")
      .filter({ hasText: keyLabel })
      .first();
    await expect(createdRow).toBeVisible();
    await expect(createdRow).toContainText(rawKey.slice(0, 12));
    await expect(createdRow).toContainText("active");

    // Two-step inline revoke transitions key to revoked and persists across page reload
    await createdRow.getByRole("button", { name: "Revoke" }).click();
    await expect(createdRow.getByRole("button", { name: "Confirm revoke" })).toBeVisible();
    await createdRow.getByRole("button", { name: "Confirm revoke" }).click();

    await expect(createdRow).toContainText("revoked");
    await expect(createdRow.getByRole("button", { name: "Revoke" })).toBeHidden();

    await page.reload();
    await page.getByRole("button", { name: "MCP & Keys" }).click();
    const reloadedRow = page
      .getByRole("dialog", { name: "MCP Server & API Keys" })
      .getByTestId("mcp-api-key-row")
      .filter({ hasText: keyLabel })
      .first();
    await expect(reloadedRow).toContainText("revoked");
  });
});
