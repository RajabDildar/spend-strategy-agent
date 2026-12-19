import type { Metadata } from "next";
import Link from "next/link";
import { BackendStatusBanner } from "@/components/BackendStatusBanner";
import { NavLinks } from "@/components/NavLinks";
import "./globals.css";

export const metadata: Metadata = {
  title: "Spend Strategy Agent · Verified Ad Budget Allocation",
  description:
    "Allocate marketing budgets using only evidence settled by your cutoff date, with deterministic safety guardrails and live verification traces.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[var(--bg-canvas)] font-sans text-[var(--ink-primary)] antialiased">
        <header className="sticky top-0 z-30 border-b border-[var(--border-hairline)] bg-white/95 backdrop-blur-xs">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3 sm:px-6 lg:px-8">
            <div className="flex flex-wrap items-center gap-3 sm:gap-6">
              <Link
                href="/"
                className="group flex items-center gap-2.5 rounded-md transition-opacity hover:opacity-85 sm:gap-3"
              >
                <span
                  aria-hidden="true"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-[var(--border-strong)] bg-[var(--ink-primary)] text-white"
                >
                  <svg
                    viewBox="0 0 20 20"
                    className="h-4 w-4"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.75"
                  >
                    <line x1="4" y1="15" x2="4" y2="10" />
                    <line x1="10" y1="15" x2="10" y2="5" />
                    <line x1="16" y1="15" x2="16" y2="8" />
                    <line x1="2" y1="15.5" x2="18" y2="15.5" />
                  </svg>
                </span>
                <div className="leading-tight">
                  <span className="block text-sm font-semibold tracking-tight text-[var(--ink-primary)]">
                    Spend Strategy Agent
                  </span>
                  <span className="hidden text-[11px] text-[var(--ink-muted)] sm:block">
                    Verified Ad Budget Allocation
                  </span>
                </div>
              </Link>

              <NavLinks />
            </div>

            <BackendStatusBanner />
          </div>
        </header>

        <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">{children}</main>
      </body>
    </html>
  );
}
