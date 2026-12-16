import type { Metadata } from "next";
import Link from "next/link";
import { BarChart3 } from "lucide-react";
import { BackendStatusBanner } from "@/components/BackendStatusBanner";
import { ThemeToggle } from "@/components/ThemeToggle";
import "./globals.css";

export const metadata: Metadata = {
  title: "Spend Strategy Agent · Agency Dashboard",
  description:
    "Temporal-cutoff marketing budget allocation, guardrail verification, and LangGraph trace explorer.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased transition-colors dark:bg-slate-950 dark:text-slate-100">
        <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur-md dark:border-slate-800/80 dark:bg-slate-950/85">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
            <div className="flex items-center gap-6">
              <Link href="/" className="flex items-center gap-2.5">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
                  <BarChart3 className="h-5 w-5" />
                </span>
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold tracking-tight text-slate-900 dark:text-white">
                      Spend Strategy Agent
                    </span>
                    <span className="rounded-md border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-indigo-700 dark:border-indigo-500/30 dark:bg-indigo-950/70 dark:text-indigo-300">
                      v3.0
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Marketing Allocation &amp; Guardrail Control Plane
                  </p>
                </div>
              </Link>

              <nav aria-label="Primary" className="hidden items-center gap-1 sm:flex">
                <Link
                  href="/"
                  className="rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-900 dark:bg-slate-800 dark:text-white"
                >
                  Campaigns &amp; Cases
                </Link>
              </nav>
            </div>

            <div className="flex items-center gap-2.5">
              <BackendStatusBanner />
              <ThemeToggle />
            </div>
          </div>
        </header>

        <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">{children}</main>
      </body>
    </html>
  );
}
