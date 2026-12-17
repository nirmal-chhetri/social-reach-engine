import type { Metadata } from "next";
import { Suspense } from "react";
import { StudioWorkspace } from "@/components/StudioWorkspace";

export const metadata: Metadata = {
  title: "Studio — Social Reach Engine",
  description:
    "Cross-platform publishing studio with Exact Mode lock, visual schedule calendar, short-form video packaging, and MCP server.",
};

export default function StudioPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-5xl px-6 py-10 text-sm text-[var(--muted)]">
          Loading Social Reach Engine Studio…
        </div>
      }
    >
      <StudioWorkspace />
    </Suspense>
  );
}
