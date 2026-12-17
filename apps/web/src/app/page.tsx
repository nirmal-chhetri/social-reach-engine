import type { Metadata } from "next";
import { LandingPage } from "@/components/LandingPage";

export const metadata: Metadata = {
  title: "Social Reach Engine — Creator Publishing Studio & MCP Server",
  description:
    "Publish across LinkedIn, Instagram Reels, Facebook, YouTube Shorts, TikTok Draft Inbox, and X with Exact Mode verbatim lock, short-form AI video packaging, visual scheduling, and an MCP server.",
  alternates: {
    canonical: "/",
  },
  openGraph: {
    title: "Social Reach Engine — Creator Publishing Studio & MCP Server",
    description:
      "Cross-platform publishing without surrendering creative control. Exact Mode lock, short-form AI video packaging, visual calendar, BYOK free tier, and MCP server.",
    type: "website",
    url: "/",
    images: [
      {
        url: "/og.png",
        width: 1200,
        height: 630,
        alt: "Social Reach Engine — Creator Publishing Studio & MCP Server",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Social Reach Engine — Creator Publishing Studio & MCP Server",
    description:
      "Cross-platform publishing without surrendering creative control. Exact Mode lock, short-form AI video packaging, visual calendar, BYOK free tier, and MCP server.",
    images: ["/og.png"],
  },
};

export default function HomePage() {
  return <LandingPage />;
}
