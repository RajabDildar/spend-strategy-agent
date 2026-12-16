"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  extractErrorDetail,
  getApiBaseUrl,
  parseRetryAfterSeconds,
  type AllocateRequest,
  type AllocateUsageSummary,
  type CampaignPlan,
  type SSENodeCompletedPayload,
  type SSERunCompletedPayload,
  type SSERunErrorPayload,
  type SSERunStartedPayload,
  type SSEToolCalledPayload,
  type SSEVerifierResultPayload,
  type VerifierAuditModel,
} from "@/lib/api";

export type StreamStatus =
  | "idle"
  | "streaming"
  | "completed"
  | "cancelled"
  | "rate_limited"
  | "error";

export type TimelineEntry =
  | {
      id: string;
      kind: "run_started";
      receivedAtMs: number;
      payload: SSERunStartedPayload;
    }
  | {
      id: string;
      kind: "node_completed";
      receivedAtMs: number;
      payload: SSENodeCompletedPayload;
    }
  | {
      id: string;
      kind: "tool_called";
      receivedAtMs: number;
      payload: SSEToolCalledPayload;
    }
  | {
      id: string;
      kind: "verifier_result";
      receivedAtMs: number;
      payload: SSEVerifierResultPayload;
    }
  | {
      id: string;
      kind: "run_completed";
      receivedAtMs: number;
      payload: SSERunCompletedPayload;
    }
  | {
      id: string;
      kind: "run_error";
      receivedAtMs: number;
      payload: SSERunErrorPayload;
    };

export interface RateLimitInfo {
  message: string;
  retryAfterSeconds: number | null;
}

export interface UseAllocateStreamResult {
  status: StreamStatus;
  timeline: TimelineEntry[];
  runStarted: SSERunStartedPayload | null;
  finalPlan: CampaignPlan | null;
  usage: AllocateUsageSummary | null;
  verifierResult: VerifierAuditModel | null;
  fallbackUsed: boolean;
  retriesUsed: number;
  activeNode: string | null;
  errorMessage: string | null;
  rateLimitInfo: RateLimitInfo | null;
  retryCountdownSeconds: number | null;
  startStream: (req: AllocateRequest) => Promise<void>;
  cancelStream: () => void;
  reset: () => void;
}

interface ParsedSSEFrame {
  event: string;
  data: string;
}

function parseSseBlock(rawBlock: string): ParsedSSEFrame | null {
  const lines = rawBlock.split(/\r?\n/);
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) return null;
  return {
    event: eventName,
    data: dataLines.join("\n"),
  };
}

export function useAllocateStream(
  onRunCompleted?: (payload: SSERunCompletedPayload) => void,
): UseAllocateStreamResult {
  const [status, setStatus] = useState<StreamStatus>("idle");
  const [timeline, setTimeline] = useState<TimelineEntry[]>([]);
  const [runStarted, setRunStarted] = useState<SSERunStartedPayload | null>(null);
  const [finalPlan, setFinalPlan] = useState<CampaignPlan | null>(null);
  const [usage, setUsage] = useState<AllocateUsageSummary | null>(null);
  const [verifierResult, setVerifierResult] = useState<VerifierAuditModel | null>(null);
  const [fallbackUsed, setFallbackUsed] = useState(false);
  const [retriesUsed, setRetriesUsed] = useState(0);
  const [activeNode, setActiveNode] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [rateLimitInfo, setRateLimitInfo] = useState<RateLimitInfo | null>(null);
  const [retryCountdownSeconds, setRetryCountdownSeconds] = useState<number | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const seqRef = useRef(0);
  const onCompletedRef = useRef(onRunCompleted);
  onCompletedRef.current = onRunCompleted;

  useEffect(() => {
    if (retryCountdownSeconds === null || retryCountdownSeconds <= 0) {
      return;
    }
    const timer = window.setInterval(() => {
      setRetryCountdownSeconds((prev) => {
        if (prev === null || prev <= 1) return 0;
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [retryCountdownSeconds]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStatus("idle");
    setTimeline([]);
    setRunStarted(null);
    setFinalPlan(null);
    setUsage(null);
    setVerifierResult(null);
    setFallbackUsed(false);
    setRetriesUsed(0);
    setActiveNode(null);
    setErrorMessage(null);
    setRateLimitInfo(null);
    setRetryCountdownSeconds(null);
  }, []);

  const cancelStream = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
      setActiveNode(null);
      setStatus("cancelled");
    }
  }, []);

  const startStream = useCallback(async (req: AllocateRequest) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setStatus("streaming");
    setTimeline([]);
    setRunStarted(null);
    setFinalPlan(null);
    setUsage(null);
    setVerifierResult(null);
    setFallbackUsed(false);
    setRetriesUsed(0);
    setActiveNode("load_context");
    setErrorMessage(null);
    setRateLimitInfo(null);
    setRetryCountdownSeconds(null);

    const nextId = (prefix: string) => {
      seqRef.current += 1;
      return `${prefix}_${seqRef.current}`;
    };

    const handleFrame = (frame: ParsedSSEFrame) => {
      let parsed: unknown;
      try {
        parsed = JSON.parse(frame.data);
      } catch {
        return;
      }

      const now = Date.now();
      switch (frame.event) {
        case "run_started": {
          const payload = parsed as SSERunStartedPayload;
          setRunStarted(payload);
          setActiveNode("load_context");
          setTimeline((prev) => [
            ...prev,
            { id: nextId("run_started"), kind: "run_started", receivedAtMs: now, payload },
          ]);
          break;
        }
        case "node_completed": {
          const payload = parsed as SSENodeCompletedPayload;
          if (payload.node === "load_context") setActiveNode("agent");
          else if (payload.node === "agent") setActiveNode("verify");
          else if (payload.node === "verify") {
            const passed = Boolean(payload.summary?.passed);
            setActiveNode(passed ? "save_trace" : "agent");
          } else if (payload.node === "save_trace") {
            setActiveNode(null);
          }
          setTimeline((prev) => [
            ...prev,
            { id: nextId("node"), kind: "node_completed", receivedAtMs: now, payload },
          ]);
          break;
        }
        case "tool_called": {
          const payload = parsed as SSEToolCalledPayload;
          setTimeline((prev) => [
            ...prev,
            { id: nextId("tool"), kind: "tool_called", receivedAtMs: now, payload },
          ]);
          break;
        }
        case "verifier_result": {
          const payload = parsed as SSEVerifierResultPayload;
          setRetriesUsed(payload.retry_count);
          setTimeline((prev) => [
            ...prev,
            { id: nextId("verify"), kind: "verifier_result", receivedAtMs: now, payload },
          ]);
          break;
        }
        case "run_completed": {
          const payload = parsed as SSERunCompletedPayload;
          setFinalPlan(payload.plan);
          setUsage(payload.usage);
          setFallbackUsed(payload.fallback_used);
          setRetriesUsed(payload.retries_used);
          setVerifierResult(payload.verifier_result ?? null);
          setActiveNode(null);
          setStatus("completed");
          setTimeline((prev) => [
            ...prev,
            { id: nextId("done"), kind: "run_completed", receivedAtMs: now, payload },
          ]);
          onCompletedRef.current?.(payload);
          break;
        }
        case "run_error": {
          const payload = parsed as SSERunErrorPayload;
          setActiveNode(null);
          setStatus("error");
          setErrorMessage(`[${payload.error_code}] ${payload.message}`);
          setTimeline((prev) => [
            ...prev,
            { id: nextId("err"), kind: "run_error", receivedAtMs: now, payload },
          ]);
          break;
        }
        default:
          break;
      }
    };

    try {
      const url = `${getApiBaseUrl()}/api/v1/allocate/stream`;
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
        signal: controller.signal,
        cache: "no-store",
      });

      if (response.status === 429) {
        const retrySec = parseRetryAfterSeconds(response);
        const detail = await extractErrorDetail(response);
        setActiveNode(null);
        setStatus("rate_limited");
        setRateLimitInfo({
          message:
            detail ||
            "Public demo rate limit reached. Please wait briefly before running another allocation.",
          retryAfterSeconds: retrySec,
        });
        setRetryCountdownSeconds(retrySec);
        return;
      }

      if (!response.ok) {
        const detail = await extractErrorDetail(response);
        setActiveNode(null);
        setStatus("error");
        setErrorMessage(`HTTP ${response.status}: ${detail}`);
        return;
      }

      if (!response.body) {
        setActiveNode(null);
        setStatus("error");
        setErrorMessage("Streaming response body is unavailable in this browser.");
        return;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      let completedCleanly = false;

      const drainBuffer = (flushAll: boolean) => {
        const normalized = buffer.replace(/\r\n/g, "\n");
        const parts = normalized.split("\n\n");
        if (!flushAll) {
          buffer = parts.pop() ?? "";
        } else {
          buffer = "";
        }

        for (const block of parts) {
          const trimmed = block.trim();
          if (!trimmed) continue;
          const frame = parseSseBlock(trimmed);
          if (frame) {
            if (frame.event === "run_completed" || frame.event === "run_error") {
              completedCleanly = true;
            }
            handleFrame(frame);
          }
        }
      };

      while (true) {
        const { value, done } = await reader.read();
        if (controller.signal.aborted) {
          return;
        }
        if (value) {
          buffer += decoder.decode(value, { stream: !done });
          drainBuffer(false);
        }
        if (done) {
          buffer += decoder.decode();
          drainBuffer(true);
          break;
        }
      }

      if (!controller.signal.aborted && !completedCleanly) {
        setActiveNode(null);
        setStatus((prev) => (prev === "streaming" ? "error" : prev));
        setErrorMessage((prev) => prev ?? "SSE stream closed before completion.");
      }
    } catch (err) {
      if (controller.signal.aborted || (err instanceof DOMException && err.name === "AbortError")) {
        setActiveNode(null);
        setStatus("cancelled");
        return;
      }
      setActiveNode(null);
      setStatus("error");
      setErrorMessage(err instanceof Error ? err.message : "Failed to stream allocation.");
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
    }
  }, []);

  return {
    status,
    timeline,
    runStarted,
    finalPlan,
    usage,
    verifierResult,
    fallbackUsed,
    retriesUsed,
    activeNode,
    errorMessage,
    rateLimitInfo,
    retryCountdownSeconds,
    startStream,
    cancelStream,
    reset,
  };
}
