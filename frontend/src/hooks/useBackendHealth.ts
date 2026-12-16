"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchHealth, type HealthResponse } from "@/lib/api";

export type BackendHealthStatus = "checking" | "waking" | "healthy" | "error";

export interface BackendHealthState {
  status: BackendHealthStatus;
  health: HealthResponse | null;
  elapsedSeconds: number;
  error: string | null;
  refresh: () => void;
}

const COLD_START_THRESHOLD_MS = 3000;
const MAX_WAKE_WAIT_MS = 60000;
const RETRY_DELAY_MS = 3000;

function isTransientWakeError(err: unknown): boolean {
  if (err instanceof ApiError) {
    return err.status === 502 || err.status === 503 || err.status === 504;
  }
  // TypeError is thrown by fetch() on network/connection refused/cold-start reset
  return err instanceof TypeError;
}

export function useBackendHealth(): BackendHealthState {
  const [status, setStatus] = useState<BackendHealthStatus>("checking");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [attemptSeq, setAttemptSeq] = useState(0);

  const mountedRef = useRef(true);

  const refresh = useCallback(() => {
    setAttemptSeq((n) => n + 1);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    const controller = new AbortController();
    const startedAt = Date.now();
    let settled = false;

    setStatus("checking");
    setError(null);
    setElapsedSeconds(0);

    const coldStartTimer = window.setTimeout(() => {
      if (!settled && mountedRef.current) {
        setStatus("waking");
      }
    }, COLD_START_THRESHOLD_MS);

    const ticker = window.setInterval(() => {
      if (!settled && mountedRef.current) {
        setElapsedSeconds(Math.floor((Date.now() - startedAt) / 1000));
      }
    }, 1000);

    const sleep = (ms: number) =>
      new Promise<void>((resolve) => {
        const id = window.setTimeout(resolve, ms);
        controller.signal.addEventListener(
          "abort",
          () => {
            window.clearTimeout(id);
            resolve();
          },
          { once: true },
        );
      });

    async function probeLoop(): Promise<void> {
      while (!controller.signal.aborted && mountedRef.current) {
        try {
          const payload = await fetchHealth(controller.signal);
          if (controller.signal.aborted || !mountedRef.current) return;
          settled = true;
          window.clearTimeout(coldStartTimer);
          window.clearInterval(ticker);
          setHealth(payload);
          setStatus("healthy");
          setError(null);
          setElapsedSeconds(Math.floor((Date.now() - startedAt) / 1000));
          return;
        } catch (err) {
          if (controller.signal.aborted || !mountedRef.current) return;
          const elapsed = Date.now() - startedAt;
          if (isTransientWakeError(err) && elapsed < MAX_WAKE_WAIT_MS) {
            if (elapsed >= COLD_START_THRESHOLD_MS) {
              setStatus("waking");
            }
            await sleep(RETRY_DELAY_MS);
            continue;
          }
          settled = true;
          window.clearTimeout(coldStartTimer);
          window.clearInterval(ticker);
          setStatus("error");
          setError(err instanceof Error ? err.message : "Backend health check failed");
          return;
        }
      }
    }

    void probeLoop();

    return () => {
      mountedRef.current = false;
      settled = true;
      window.clearTimeout(coldStartTimer);
      window.clearInterval(ticker);
      controller.abort();
    };
  }, [attemptSeq]);

  return { status, health, elapsedSeconds, error, refresh };
}
