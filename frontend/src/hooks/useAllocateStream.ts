"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  extractErrorInfo,
  getApiBaseUrl,
  parseRetryAfterSeconds,
  type AllocateRequest,
  type AllocateUsageSummary,
  type CampaignPlan,
  type ResumeAllocationRequest,
  type SSEApprovalRequiredPayload,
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
  | "approval_required"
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
      kind: "approval_required";
      receivedAtMs: number;
      payload: SSEApprovalRequiredPayload;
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

export interface ResumeErrorInfo {
  errorCode: string | null;
  message: string;
  isSessionExpired: boolean;
}

export interface UseAllocateStreamResult {
  status: StreamStatus;
  timeline: TimelineEntry[];
  runStarted: SSERunStartedPayload | null;
  finalPlan: CampaignPlan | null;
  pendingApproval: SSEApprovalRequiredPayload | null;
  usage: AllocateUsageSummary | null;
  verifierResult: VerifierAuditModel | null;
  fallbackUsed: boolean;
  retriesUsed: number;
  activeNode: string | null;
  errorMessage: string | null;
  rateLimitInfo: RateLimitInfo | null;
  retryCountdownSeconds: number | null;
  isResuming: boolean;
  resumeError: ResumeErrorInfo | null;
  lastRequest: AllocateRequest | null;
  startStream: (req: AllocateRequest) => Promise<void>;
  resumeStream: (
    threadId: string,
    decision: Pick<ResumeAllocationRequest, "approved" | "feedback">,
  ) => Promise<void>;
  rerunLastRequest: () => Promise<void>;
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
  const [pendingApproval, setPendingApproval] =
    useState<SSEApprovalRequiredPayload | null>(null);
  const [usage, setUsage] = useState<AllocateUsageSummary | null>(null);
  const [verifierResult, setVerifierResult] = useState<VerifierAuditModel | null>(null);
  const [fallbackUsed, setFallbackUsed] = useState(false);
  const [retriesUsed, setRetriesUsed] = useState(0);
  const [activeNode, setActiveNode] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [rateLimitInfo, setRateLimitInfo] = useState<RateLimitInfo | null>(null);
  const [retryCountdownSeconds, setRetryCountdownSeconds] = useState<number | null>(null);
  const [isResuming, setIsResuming] = useState(false);
  const [resumeError, setResumeError] = useState<ResumeErrorInfo | null>(null);
  const [lastRequest, setLastRequest] = useState<AllocateRequest | null>(null);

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
    setPendingApproval(null);
    setUsage(null);
    setVerifierResult(null);
    setFallbackUsed(false);
    setRetriesUsed(0);
    setActiveNode(null);
    setErrorMessage(null);
    setRateLimitInfo(null);
    setRetryCountdownSeconds(null);
    setIsResuming(false);
    setResumeError(null);
  }, []);

  const cancelStream = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
      setActiveNode(null);
      setIsResuming(false);
      setStatus("cancelled");
    }
  }, []);

  const consumeSseStream = useCallback(
    async (
      url: string,
      body: unknown,
      controller: AbortController,
      { onHttpError }: { onHttpError?: (response: Response) => Promise<boolean> } = {},
    ) => {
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
            } else if (payload.node === "approval_gate") {
              const decision = payload.summary?.decision;
              setActiveNode(decision === "approved" ? "save_trace" : "agent");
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
          case "approval_required": {
            const payload = parsed as SSEApprovalRequiredPayload;
            setPendingApproval(payload);
            setUsage(payload.usage);
            setFallbackUsed(payload.fallback_used);
            setRetriesUsed(payload.retries_used);
            setVerifierResult(payload.verifier_result ?? null);
            setResumeError(null);
            setActiveNode("approval_gate");
            setStatus("approval_required");
            setTimeline((prev) => [
              ...prev,
              {
                id: nextId("approval"),
                kind: "approval_required",
                receivedAtMs: now,
                payload,
              },
            ]);
            break;
          }
          case "run_completed": {
            const payload = parsed as SSERunCompletedPayload;
            setPendingApproval(null);
            setResumeError(null);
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

      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: controller.signal,
        cache: "no-store",
      });

      if (response.status === 429) {
        const retrySec = parseRetryAfterSeconds(response);
        const { detail } = await extractErrorInfo(response);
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
        if (onHttpError && (await onHttpError(response))) {
          return;
        }
        const { detail } = await extractErrorInfo(response);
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
      let terminatedCleanly = false;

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
            if (
              frame.event === "run_completed" ||
              frame.event === "run_error" ||
              frame.event === "approval_required"
            ) {
              terminatedCleanly = true;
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

      if (!controller.signal.aborted && !terminatedCleanly) {
        setActiveNode(null);
        setStatus((prev) => (prev === "streaming" ? "error" : prev));
        setErrorMessage((prev) => prev ?? "SSE stream closed before completion.");
      }
    },
    [],
  );

  const startStream = useCallback(
    async (req: AllocateRequest) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setLastRequest(req);
      setStatus("streaming");
      setTimeline([]);
      setRunStarted(null);
      setFinalPlan(null);
      setPendingApproval(null);
      setUsage(null);
      setVerifierResult(null);
      setFallbackUsed(false);
      setRetriesUsed(0);
      setActiveNode("load_context");
      setErrorMessage(null);
      setRateLimitInfo(null);
      setRetryCountdownSeconds(null);
      setIsResuming(false);
      setResumeError(null);

      try {
        await consumeSseStream(`${getApiBaseUrl()}/api/v1/allocate/stream`, req, controller);
      } catch (err) {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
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
    },
    [consumeSseStream],
  );

  const resumeStream = useCallback(
    async (
      threadId: string,
      decision: Pick<ResumeAllocationRequest, "approved" | "feedback">,
    ) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setIsResuming(true);
      setResumeError(null);
      setErrorMessage(null);
      setStatus("streaming");
      setActiveNode("approval_gate");

      try {
        const url = `${getApiBaseUrl()}/api/v1/allocate/${encodeURIComponent(threadId)}/resume`;
        await consumeSseStream(
          url,
          {
            approved: decision.approved,
            feedback: decision.feedback ?? null,
            stream: true,
          },
          controller,
          {
            onHttpError: async (response) => {
              const { detail, errorCode } = await extractErrorInfo(response);
              const isSessionExpired =
                response.status === 404 && errorCode === "SESSION_EXPIRED";
              setResumeError({
                errorCode,
                message: detail,
                isSessionExpired,
              });
              setStatus("approval_required");
              setActiveNode("approval_gate");
              return true;
            },
          },
        );
      } catch (err) {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          setActiveNode(null);
          setStatus("cancelled");
          return;
        }
        setResumeError({
          errorCode: null,
          message: err instanceof Error ? err.message : "Failed to resume approval session.",
          isSessionExpired: false,
        });
        setStatus("approval_required");
      } finally {
        setIsResuming(false);
        if (abortRef.current === controller) {
          abortRef.current = null;
        }
      }
    },
    [consumeSseStream],
  );

  const rerunLastRequest = useCallback(async () => {
    if (!lastRequest) return;
    await startStream(lastRequest);
  }, [lastRequest, startStream]);

  return {
    status,
    timeline,
    runStarted,
    finalPlan,
    pendingApproval,
    usage,
    verifierResult,
    fallbackUsed,
    retriesUsed,
    activeNode,
    errorMessage,
    rateLimitInfo,
    retryCountdownSeconds,
    isResuming,
    resumeError,
    lastRequest,
    startStream,
    resumeStream,
    rerunLastRequest,
    cancelStream,
    reset,
  };
}
