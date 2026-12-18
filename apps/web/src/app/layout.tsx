import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/plus-jakarta-sans";
import type { Metadata } from "next";
import "./globals.css";

const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL?.trim().replace(/\/$/, "") ||
  "https://social-reach-engine.pages.dev";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: "Social Reach Engine — Cross-Platform Distribution Workbench",
  description:
    "Drop your asset once, inspect platform compatibility, optimize reach cleanly, and measure shares and saves across channels.",
  alternates: {
    canonical: "/",
  },
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "32x32" },
      { url: "/icon.svg", type: "image/svg+xml" },
    ],
    apple: [{ url: "/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
  openGraph: {
    siteName: "Social Reach Engine",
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
      "Publish across LinkedIn, Instagram Reels, Facebook, YouTube Shorts, TikTok Draft Inbox, and X with Exact Mode verbatim lock and MCP automation.",
    images: ["/og.png"],
  },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">{children}</body>
    </html>
  );
}
