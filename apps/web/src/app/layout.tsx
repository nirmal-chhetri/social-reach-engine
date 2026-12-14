import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/plus-jakarta-sans";
import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Social Reach Engine — Cross-Platform Distribution Workbench",
  description:
    "Drop your asset once, inspect platform compatibility, optimize reach cleanly, and measure shares and saves across channels.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">{children}</body>
    </html>
  );
}
