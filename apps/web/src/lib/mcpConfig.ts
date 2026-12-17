export type McpClientTarget = "antigravity" | "cursor" | "claude-desktop" | "remote-http";
export type McpTransportMode = "remote" | "local";

export interface McpClientOption {
  id: McpClientTarget;
  label: string;
  supportsLocalStdio: boolean;
}

export interface McpSnippetResult {
  client: McpClientTarget;
  transport: McpTransportMode;
  filePath: string;
  language: "json" | "bash";
  endpointUrl: string;
  code: string;
  note: string;
}

export const MCP_CLIENT_OPTIONS: McpClientOption[] = [
  { id: "antigravity", label: "Antigravity", supportsLocalStdio: true },
  { id: "cursor", label: "Cursor", supportsLocalStdio: true },
  { id: "claude-desktop", label: "Claude Desktop", supportsLocalStdio: true },
  { id: "remote-http", label: "Remote HTTP", supportsLocalStdio: false },
];

export const DEFAULT_MCP_KEY_PLACEHOLDER = "YOUR_SRE_MCP_API_KEY";

export function buildMcpEndpointUrl(apiBaseUrl: string): string {
  const normalized = apiBaseUrl.trim().replace(/\/+$/, "") || "http://127.0.0.1:8000";
  return `${normalized}/mcp`;
}

function buildStdioConfigJson(tokenValue: string): string {
  return JSON.stringify(
    {
      mcpServers: {
        "social-reach-engine": {
          command: "uv",
          args: [
            "run",
            "--directory",
            "/path/to/social-reach-engine",
            "python",
            "-m",
            "sre.mcp.cli",
          ],
          env: {
            PYTHONPATH: "apps/api/src",
            SRE_MCP_API_KEY: tokenValue,
          },
        },
      },
    },
    null,
    2
  );
}

export function buildMcpClientSnippet(options: {
  client: McpClientTarget;
  transport: McpTransportMode;
  apiBaseUrl: string;
  embeddedKey?: string | null;
}): McpSnippetResult {
  const endpointUrl = buildMcpEndpointUrl(options.apiBaseUrl);
  const effectiveTransport: McpTransportMode =
    options.client === "remote-http" ? "remote" : options.transport;
  const liveKey = options.embeddedKey?.trim() || null;
  const genericToken = liveKey ?? DEFAULT_MCP_KEY_PLACEHOLDER;

  if (options.client === "antigravity") {
    if (effectiveTransport === "local") {
      return {
        client: "antigravity",
        transport: "local",
        filePath: "~/.gemini/config/mcp_config.json",
        language: "json",
        endpointUrl,
        code: buildStdioConfigJson(genericToken),
        note: "Replace /path/to/social-reach-engine with your local clone path. Key revocation takes effect immediately on the next tool call.",
      };
    }

    return {
      client: "antigravity",
      transport: "remote",
      filePath: "~/.gemini/config/mcp_config.json",
      language: "json",
      endpointUrl,
      code: JSON.stringify(
        {
          mcpServers: {
            "social-reach-engine": {
              serverUrl: endpointUrl,
              headers: {
                Authorization: `Bearer ${genericToken}`,
              },
            },
          },
        },
        null,
        2
      ),
      note: "Uses stateless Streamable HTTP so cold starts and backend deploys never drop active agent sessions.",
    };
  }

  if (options.client === "cursor") {
    if (effectiveTransport === "local") {
      return {
        client: "cursor",
        transport: "local",
        filePath: ".cursor/mcp.json",
        language: "json",
        endpointUrl,
        code: buildStdioConfigJson(liveKey ?? "${env:SRE_MCP_API_KEY}"),
        note: "Cursor expands ${env:SRE_MCP_API_KEY} automatically if you export it in your shell instead of pasting a raw key.",
      };
    }

    const cursorToken = liveKey ?? "${env:SRE_MCP_API_KEY}";
    return {
      client: "cursor",
      transport: "remote",
      filePath: ".cursor/mcp.json",
      language: "json",
      endpointUrl,
      code: JSON.stringify(
        {
          mcpServers: {
            "social-reach-engine": {
              url: endpointUrl,
              headers: {
                Authorization: `Bearer ${cursorToken}`,
              },
            },
          },
        },
        null,
        2
      ),
      note: "Works in project-level .cursor/mcp.json or global ~/.cursor/mcp.json with zero local server setup.",
    };
  }

  if (options.client === "claude-desktop") {
    if (effectiveTransport === "local") {
      return {
        client: "claude-desktop",
        transport: "local",
        filePath: "claude_desktop_config.json",
        language: "json",
        endpointUrl,
        code: buildStdioConfigJson(genericToken),
        note: "Runs the local stdio MCP server directly through uv. Restart Claude Desktop after editing claude_desktop_config.json.",
      };
    }

    const isPlainHttp = endpointUrl.toLowerCase().startsWith("http://");
    const remoteArgs = [
      "-y",
      "mcp-remote",
      endpointUrl,
      ...(isPlainHttp ? ["--allow-http"] : []),
      "--header",
      `Authorization: Bearer ${genericToken}`,
    ];
    return {
      client: "claude-desktop",
      transport: "remote",
      filePath: "claude_desktop_config.json",
      language: "json",
      endpointUrl,
      code: JSON.stringify(
        {
          mcpServers: {
            "social-reach-engine": {
              command: "npx",
              args: remoteArgs,
            },
          },
        },
        null,
        2
      ),
      note: "Bridges remote Streamable HTTP via mcp-remote. You can also connect directly to the URL in Claude Desktop Custom Connectors.",
    };
  }

  const cliAndCurl = [
    "# 1. Claude Code / CLI quick registration",
    `claude mcp add --transport http social-reach-engine ${endpointUrl} \\`,
    `  --header "Authorization: Bearer ${genericToken}"`,
    "",
    "# 2. Direct JSON-RPC smoke test (AI video pipelines / n8n / scripts)",
    `curl -sS -X POST "${endpointUrl}" \\`,
    `  -H "Authorization: Bearer ${genericToken}" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -H "Accept: application/json, text/event-stream" \\`,
    `  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"pipeline","version":"1.0.0"}}}'`,
  ].join("\n");

  return {
    client: "remote-http",
    transport: "remote",
    filePath: endpointUrl,
    language: "bash",
    endpointUrl,
    code: cliAndCurl,
    note: "Call /mcp from Claude Code, n8n HTTP nodes, or any custom AI-video pipeline with Bearer authentication.",
  };
}
