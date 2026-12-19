"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Eye,
  Film,
  Image as ImageIcon,
  Languages,
  Loader2,
  MessageSquareText,
  Play,
  Sparkles,
  UploadCloud,
  Volume2,
  Zap,
} from "lucide-react";
import {
  ApiError,
  getMediaUrl,
  uploadMediaCreative,
  type AdModel,
  type CaseContextResponse,
  type CreativeInspectionResult,
  type CreativeRecommendationItem,
  type MediaUploadResponse,
  type TraceResponse,
  type VideoSegmentMetricModel,
} from "@/lib/api";

const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp", ".mp4"];
const VIDEO_EXT_RE = /\.(mp4|mov)(\?|$)/i;
const TIMESTAMP_RE = /(\d{1,2}:\d{2}(?:\.\d+)?)/;

function parseTimestampSeconds(ts: string): number | null {
  const match = ts.trim().match(/^(\d{1,2}):(\d{2}(?:\.\d+)?)$/);
  if (!match) return null;
  const mins = Number(match[1]);
  const secs = Number(match[2]);
  if (!Number.isFinite(mins) || !Number.isFinite(secs)) return null;
  return mins * 60 + secs;
}

function msToMmSs(ms: number): string {
  const totalSec = ms / 1000;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec - mins * 60;
  const secRounded = Math.round(secs * 10) / 10;
  const whole = Math.floor(secRounded);
  if (Math.abs(secRounded - whole) < 1e-6) {
    return `${String(mins).padStart(2, "0")}:${String(whole).padStart(2, "0")}`;
  }
  const intPart = Math.floor(secRounded);
  const fracPart = Math.round((secRounded - intPart) * 10);
  return `${String(mins).padStart(2, "0")}:${String(intPart).padStart(2, "0")}.${fracPart}`;
}

interface HydratedInspection {
  adId: string;
  cacheHit: boolean;
  model?: string | null;
  inspection: CreativeInspectionResult;
}

function extractInspectionsFromTrace(
  trace: TraceResponse | null,
): Map<string, HydratedInspection> {
  const map = new Map<string, HydratedInspection>();
  if (!trace || !Array.isArray(trace.tool_calls)) return map;

  for (const tc of trace.tool_calls) {
    if (tc.tool !== "inspect_creative_media") continue;
    const result = tc.result as Record<string, unknown> | undefined;
    if (!result || typeof result !== "object") continue;
    const adId = typeof result.ad_id === "string" ? result.ad_id : null;
    const inspection = result.inspection as CreativeInspectionResult | undefined;
    if (adId && inspection && typeof inspection === "object") {
      map.set(adId, {
        adId,
        cacheHit: Boolean(tc.cache_hit ?? result.cache_hit),
        inspection,
      });
    }
  }
  return map;
}

interface CreativeInspectorProps {
  context: CaseContextResponse;
  trace: TraceResponse | null;
  recommendations: CreativeRecommendationItem[];
}

export function CreativeInspector({
  context,
  trace,
  recommendations,
}: CreativeInspectorProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [uploadedCreatives, setUploadedCreatives] = useState<MediaUploadResponse[]>([]);
  const [selectedKey, setSelectedKey] = useState<string>("");
  const [activeSeekLabel, setActiveSeekLabel] = useState<string | null>(null);
  const [uploadDrawerOpen, setUploadDrawerOpen] = useState(false);

  // Upload state
  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadRateLimited, setUploadRateLimited] = useState(false);
  const [uploadAdId, setUploadAdId] = useState("");
  const [uploadAdCopy, setUploadAdCopy] = useState("");
  const [uploadCta, setUploadCta] = useState("");

  const caseAds: AdModel[] = useMemo(
    () => [...(context.client_ads ?? []), ...(context.peer_ads ?? [])],
    [context.client_ads, context.peer_ads],
  );

  const inspectionsByAd = useMemo(() => extractInspectionsFromTrace(trace), [trace]);

  const segsByAd = useMemo(() => {
    const map = new Map<string, VideoSegmentMetricModel[]>();
    for (const seg of context.video_segment_metrics ?? []) {
      if (!seg.ad_id) continue;
      const list = map.get(seg.ad_id) ?? [];
      list.push(seg);
      map.set(seg.ad_id, list);
    }
    return map;
  }, [context.video_segment_metrics]);

  useEffect(() => {
    if (!selectedKey && caseAds.length > 0) {
      setSelectedKey(`ad:${caseAds[0].ad_id}`);
    }
  }, [caseAds, selectedKey]);

  const selectedUpload = useMemo(() => {
    if (!selectedKey.startsWith("upload:")) return null;
    const sha = selectedKey.slice(7);
    return uploadedCreatives.find((u) => u.sha256 === sha || u.filename === sha) ?? null;
  }, [selectedKey, uploadedCreatives]);

  const selectedAd = useMemo(() => {
    if (!selectedKey.startsWith("ad:")) return null;
    const adId = selectedKey.slice(3);
    return caseAds.find((a) => a.ad_id === adId) ?? null;
  }, [selectedKey, caseAds]);

  const activeMediaUrl = useMemo(() => {
    if (selectedUpload) {
      return getMediaUrl(selectedUpload.media_url);
    }
    if (selectedAd) {
      const path = selectedAd.media_paths?.[0] || selectedAd.media_path;
      return getMediaUrl(path);
    }
    return "";
  }, [selectedUpload, selectedAd]);

  const isVideo = useMemo(() => {
    if (selectedUpload) {
      return (
        selectedUpload.mime_type.startsWith("video/") ||
        selectedUpload.inspection.media_kind === "video"
      );
    }
    if (selectedAd) {
      const path = selectedAd.media_paths?.[0] || selectedAd.media_path;
      return VIDEO_EXT_RE.test(path);
    }
    return false;
  }, [selectedUpload, selectedAd]);

  const activeInspection: HydratedInspection | null = useMemo(() => {
    if (selectedUpload) {
      return {
        adId: selectedUpload.ad_id ?? selectedUpload.original_filename,
        cacheHit: selectedUpload.cache_hit,
        model: selectedUpload.model,
        inspection: selectedUpload.inspection,
      };
    }
    if (selectedAd) {
      return inspectionsByAd.get(selectedAd.ad_id) ?? null;
    }
    return null;
  }, [selectedUpload, selectedAd, inspectionsByAd]);

  const activeSegments: VideoSegmentMetricModel[] = useMemo(() => {
    if (!selectedAd) return [];
    return segsByAd.get(selectedAd.ad_id) ?? [];
  }, [selectedAd, segsByAd]);

  const activeRecommendations: CreativeRecommendationItem[] = useMemo(() => {
    if (!selectedAd) return recommendations;
    return recommendations.filter(
      (r) => !r.ad_variant_id || r.ad_variant_id === selectedAd.ad_id,
    );
  }, [selectedAd, recommendations]);

  const seekVideoTo = (rawStartTimestamp: string, badgeLabel: string) => {
    const startSec = parseTimestampSeconds(rawStartTimestamp);
    if (startSec === null) return;
    setActiveSeekLabel(badgeLabel);

    const videoEl = videoRef.current;
    if (!videoEl) return;

    const applySeek = () => {
      videoEl.currentTime = startSec;
      void videoEl.play().catch(() => {
        // Autoplay may be blocked; seeking still succeeds.
      });
    };

    if (videoEl.readyState >= 1) {
      applySeek();
    } else {
      const onLoaded = () => {
        applySeek();
      };
      videoEl.addEventListener("loadedmetadata", onLoaded, { once: true });
    }
  };

  const handleUploadFile = async (file: File) => {
    setUploadError(null);
    const lower = file.name.toLowerCase();
    if (!ALLOWED_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
      setUploadError(
        `Unsupported file extension. Allowed formats: ${ALLOWED_EXTENSIONS.join(", ")}.`,
      );
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setUploadError("File exceeds 20 MB maximum upload size.");
      return;
    }

    const formData = new FormData();
    formData.append("file", file);
    if (uploadAdId.trim()) formData.append("ad_id", uploadAdId.trim());
    if (uploadAdCopy.trim()) formData.append("ad_copy", uploadAdCopy.trim());
    if (uploadCta.trim()) formData.append("cta", uploadCta.trim());

    setUploading(true);
    setUploadError(null);
    setUploadRateLimited(false);
    try {
      const resp = await uploadMediaCreative(formData);
      setUploadedCreatives((prev) => {
        const filtered = prev.filter((item) => item.filename !== resp.filename);
        return [resp, ...filtered];
      });
      setSelectedKey(`upload:${resp.filename}`);
      setActiveSeekLabel(null);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 429) {
          setUploadRateLimited(true);
          const retryHint =
            err.retryAfterSeconds !== null ? ` Retry in ~${err.retryAfterSeconds}s.` : "";
          setUploadError(`Public demo upload limit reached. ${err.detail}${retryHint}`);
        } else {
          setUploadError(`HTTP ${err.status}: ${err.detail}`);
        }
      } else {
        setUploadError(err instanceof Error ? err.message : "Media upload failed.");
      }
    } finally {
      setUploading(false);
    }
  };

  return (
    <section
      aria-label="Creative media inspector"
      className="divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]"
    >
      {/* Header & Selector Tabs */}
      <div className="space-y-3 p-5">
        <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            <Eye className="h-4 w-4 text-[var(--accent-primary)]" />
            <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
              Creative Assets &amp; Video Timestamps
            </h2>
          </div>
          <span className="text-xs text-[var(--ink-muted)]">
            Inspect campaign ads, competitor references, and timestamped findings
          </span>
        </div>

        <div className="flex flex-wrap gap-2">
          {caseAds.map((ad) => {
            const key = `ad:${ad.ad_id}`;
            const active = selectedKey === key;
            const hasInspection = inspectionsByAd.has(ad.ad_id);
            const isVid = VIDEO_EXT_RE.test(ad.media_paths?.[0] || ad.media_path);
            return (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setSelectedKey(key);
                  setActiveSeekLabel(null);
                }}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "border-[var(--accent-primary)] bg-[var(--accent-primary)] text-white"
                    : "border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 text-[var(--ink-primary)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-subtle)]"
                }`}
              >
                {isVid ? <Film className="h-3.5 w-3.5" /> : <ImageIcon className="h-3.5 w-3.5" />}
                <span className="font-mono">{ad.ad_id}</span>
                {ad.is_peer && (
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      active
                        ? "bg-white/20 text-white"
                        : "bg-[var(--state-warn-bg)] text-[var(--state-warn-fg)]"
                    }`}
                  >
                    Peer
                  </span>
                )}
                {hasInspection && (
                  <Sparkles
                    className={`h-3 w-3 ${
                      active ? "text-white" : "text-[var(--state-pass-fg)]"
                    }`}
                  />
                )}
              </button>
            );
          })}

          {uploadedCreatives.map((up) => {
            const key = `upload:${up.filename}`;
            const active = selectedKey === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setSelectedKey(key);
                  setActiveSeekLabel(null);
                }}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "border-[var(--state-pass-fg)] bg-[var(--state-pass-fg)] text-white"
                    : "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                }`}
              >
                <UploadCloud className="h-3.5 w-3.5" />
                <span className="max-w-[140px] truncate">{up.original_filename}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Media Viewer + Structured Findings */}
      {(selectedAd || selectedUpload) && (
        <div className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] lg:grid-cols-12 lg:divide-x lg:divide-y-0">
          {/* Left: Untinted Media Stage & Copy */}
          <div className="space-y-4 p-5 lg:col-span-5">
            <div className="overflow-hidden rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]">
              {activeMediaUrl ? (
                isVideo ? (
                  <video
                    ref={videoRef}
                    key={activeMediaUrl}
                    src={activeMediaUrl}
                    controls
                    playsInline
                    preload="metadata"
                    className="max-h-80 w-full bg-black object-contain"
                  />
                ) : (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img
                    src={activeMediaUrl}
                    alt={selectedAd ? `Creative for ${selectedAd.ad_id}` : "Uploaded creative"}
                    className="max-h-80 w-full object-contain"
                  />
                )
              ) : (
                <div className="flex h-48 items-center justify-center text-xs text-[var(--ink-muted)]">
                  No creative file linked
                </div>
              )}
            </div>

            {selectedAd && (
              <div className="space-y-2 border-t border-[var(--border-hairline)] pt-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-[var(--ink-primary)]">
                    {selectedAd.brand} ({selectedAd.ad_source})
                  </span>
                  {selectedAd.cta && (
                    <span className="rounded bg-[var(--accent-tint)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
                      CTA: {selectedAd.cta}
                    </span>
                  )}
                </div>
                {selectedAd.ad_copy && (
                  <p className="leading-relaxed text-[var(--ink-secondary)]">
                    “{selectedAd.ad_copy}”
                  </p>
                )}
              </div>
            )}

            {activeSegments.length > 0 && (
              <div className="space-y-2 border-t border-[var(--border-hairline)] pt-3 text-xs">
                <p className="text-[11px] font-semibold text-[var(--ink-primary)]">
                  Video Retention &amp; CTA Segments (click to seek)
                </p>
                <div className="divide-y divide-[var(--border-hairline)] rounded-lg border border-[var(--border-hairline)]">
                  {activeSegments.map((seg) => {
                    const start = msToMmSs(seg.segment_start_ms);
                    const end = msToMmSs(seg.segment_end_ms);
                    const label = `${start}–${end}`;
                    const isSeekingThis = activeSeekLabel === label;
                    return (
                      <div
                        key={seg.segment_report_id}
                        className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
                      >
                        <button
                          type="button"
                          onClick={() => seekVideoTo(start, label)}
                          className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[11px] font-semibold transition-colors ${
                            isSeekingThis
                              ? "bg-[var(--accent-primary)] text-white"
                              : "bg-[var(--accent-tint)] text-[var(--accent-primary)] hover:bg-[var(--accent-border)]/50"
                          }`}
                        >
                          <Play className="h-2.5 w-2.5 fill-current" />
                          {label}
                        </button>
                        <div className="font-mono text-[11px] text-[var(--ink-secondary)] tabular-nums">
                          {seg.retention_pct !== null && seg.retention_pct !== undefined
                            ? `${seg.retention_pct}% retention`
                            : ""}
                          {seg.cta_clicks_per_100_starts !== null &&
                          seg.cta_clicks_per_100_starts !== undefined
                            ? ` · ${seg.cta_clicks_per_100_starts} CTA/100`
                            : ""}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Right: Structured AI Findings & Clickable Timestamps */}
          <div className="space-y-4 p-5 lg:col-span-7">
            {activeInspection ? (
              <div className="space-y-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--ink-primary)]">
                    <Sparkles className="h-4 w-4 text-[var(--accent-primary)]" />
                    Multimodal Creative Audit ({activeInspection.inspection.media_kind})
                  </span>
                  <div className="flex items-center gap-1.5">
                    {activeInspection.model && (
                      <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)]">
                        {activeInspection.model}
                      </span>
                    )}
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        activeInspection.cacheHit
                          ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                          : "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--accent-primary)]"
                      }`}
                    >
                      <Zap className="h-2.5 w-2.5" />
                      {activeInspection.cacheHit ? "Cached" : "Live Vision"}
                    </span>
                  </div>
                </div>

                <p className="max-w-[65ch] leading-relaxed text-[var(--ink-secondary)]">
                  {activeInspection.inspection.concise_summary}
                </p>

                <div className="flex flex-wrap gap-2">
                  <span className="inline-flex items-center gap-1 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/60 px-2.5 py-1 text-[11px] text-[var(--ink-primary)]">
                    <Languages className="h-3 w-3 text-[var(--ink-muted)]" />
                    Language: <strong>{activeInspection.inspection.creative_language}</strong>
                  </span>
                  {activeInspection.inspection.visible_cta && (
                    <span className="inline-flex items-center gap-1 rounded-md border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-2.5 py-1 text-[11px] font-medium text-[var(--state-pass-fg)]">
                      <CheckCircle2 className="h-3 w-3" />
                      Visible CTA: {activeInspection.inspection.visible_cta}
                    </span>
                  )}
                </div>

                {(activeInspection.inspection.visible_headlines_and_text ?? []).length > 0 && (
                  <div>
                    <p className="mb-1.5 flex items-center gap-1 text-[11px] font-semibold text-[var(--ink-secondary)]">
                      <MessageSquareText className="h-3.5 w-3.5" />
                      On-Screen Text &amp; Headlines
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {activeInspection.inspection.visible_headlines_and_text?.map((txt, idx) => (
                        <span
                          key={idx}
                          className="rounded border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/60 px-2 py-0.5 text-[11px] text-[var(--ink-primary)]"
                        >
                          {txt}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {activeInspection.inspection.audio_or_voiceover_summary && (
                  <div className="flex items-start gap-2 rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/40 p-3">
                    <Volume2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--accent-primary)]" />
                    <p className="text-[11px] leading-relaxed text-[var(--ink-secondary)]">
                      {activeInspection.inspection.audio_or_voiceover_summary}
                    </p>
                  </div>
                )}

                {(activeInspection.inspection.timestamped_scenes ?? []).length > 0 && (
                  <div className="space-y-2">
                    <p className="text-[11px] font-semibold text-[var(--ink-primary)]">
                      Timestamped Scenes (click timestamp to seek video)
                    </p>
                    <div className="divide-y divide-[var(--border-hairline)] rounded-lg border border-[var(--border-hairline)]">
                      {activeInspection.inspection.timestamped_scenes?.map((scene, idx) => {
                        const label = `${scene.start_mm_ss}–${scene.end_mm_ss}`;
                        const isSeeking = activeSeekLabel === label;
                        return (
                          <div key={idx} className="p-3">
                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                onClick={() => seekVideoTo(scene.start_mm_ss, label)}
                                disabled={!isVideo}
                                className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[11px] font-semibold transition-colors disabled:opacity-50 ${
                                  isSeeking
                                    ? "bg-[var(--accent-primary)] text-white"
                                    : "bg-[var(--accent-tint)] text-[var(--accent-primary)] hover:bg-[var(--accent-border)]/50"
                                }`}
                              >
                                <Play className="h-2.5 w-2.5 fill-current" />
                                {label}
                              </button>
                              {scene.cta_visible && (
                                <span className="rounded bg-[var(--state-pass-bg)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--state-pass-fg)]">
                                  CTA: {scene.cta_visible}
                                </span>
                              )}
                            </div>
                            <p className="mt-1.5 text-[11px] leading-relaxed text-[var(--ink-secondary)]">
                              {scene.description}
                            </p>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {(activeInspection.inspection.segment_window_analysis ?? []).length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-[11px] font-semibold text-[var(--ink-primary)]">
                      Segment Window Analysis
                    </p>
                    <div className="space-y-1.5">
                      {activeInspection.inspection.segment_window_analysis?.map((line, idx) => {
                        const tsMatch = line.match(TIMESTAMP_RE);
                        return (
                          <div
                            key={idx}
                            className="flex items-start gap-2 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/40 p-2.5 text-[11px]"
                          >
                            {tsMatch && isVideo && (
                              <button
                                type="button"
                                onClick={() => seekVideoTo(tsMatch[1], tsMatch[1])}
                                className="inline-flex shrink-0 items-center gap-1 rounded bg-[var(--accent-tint)] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[var(--accent-primary)] hover:bg-[var(--accent-border)]/50"
                              >
                                <Play className="h-2.5 w-2.5 fill-current" />
                                {tsMatch[1]}
                              </button>
                            )}
                            <span className="text-[var(--ink-secondary)]">{line}</span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-subtle)]/40 p-5 text-xs text-[var(--ink-secondary)]">
                <p className="font-semibold text-[var(--ink-primary)]">
                  No AI visual audit recorded for this creative yet
                </p>
                <p className="mt-1 leading-relaxed">
                  Run the Spend Agent when the case question asks about visual/video elements, or
                  open the custom creative uploader below to inspect a local file directly.
                </p>
              </div>
            )}

            {activeRecommendations.length > 0 && (
              <div className="space-y-2 border-t border-[var(--border-hairline)] pt-4 text-xs">
                <p className="text-[11px] font-semibold text-[var(--ink-primary)]">
                  Agent Creative Recommendations ({activeRecommendations.length})
                </p>
                <div className="divide-y divide-[var(--border-hairline)] rounded-lg border border-[var(--border-hairline)]">
                  {activeRecommendations.map((rec, idx) => {
                    const tsMatch = rec.reference?.match(TIMESTAMP_RE);
                    return (
                      <div key={idx} className="p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-[var(--ink-primary)]">
                            {rec.element}
                            {rec.ad_variant_id ? ` (${rec.ad_variant_id})` : ""}
                          </span>
                          {rec.reference && tsMatch && isVideo ? (
                            <button
                              type="button"
                              onClick={() => seekVideoTo(tsMatch[1], rec.reference ?? tsMatch[1])}
                              className="inline-flex items-center gap-1 rounded bg-[var(--accent-tint)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[var(--accent-primary)]"
                            >
                              <Play className="h-2.5 w-2.5 fill-current" />
                              {rec.reference}
                            </button>
                          ) : rec.reference ? (
                            <span className="font-mono text-[10px] text-[var(--ink-muted)]">
                              {rec.reference}
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-[var(--ink-secondary)]">{rec.proposed_change}</p>
                        {rec.reason && (
                          <p className="mt-1 text-[11px] text-[var(--ink-muted)]">{rec.reason}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Collapsible Custom Creative Upload Drawer */}
      <div className="p-4 text-xs">
        <button
          type="button"
          onClick={() => setUploadDrawerOpen((v) => !v)}
          className="inline-flex items-center gap-1.5 font-medium text-[var(--ink-primary)] transition-colors hover:text-[var(--accent-primary)]"
        >
          {uploadDrawerOpen ? (
            <ChevronDown className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" />
          )}
          <UploadCloud className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
          <span>Test a Custom Creative Upload (PNG, JPG, WebP, or MP4)</span>
        </button>

        {uploadDrawerOpen && (
          <div className="mt-4 space-y-3">
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              <input
                type="text"
                value={uploadAdId}
                onChange={(e) => setUploadAdId(e.target.value)}
                placeholder="Optional Ad ID (e.g. ad_test_01)"
                aria-label="Optional Ad ID"
                className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)]"
              />
              <input
                type="text"
                value={uploadAdCopy}
                onChange={(e) => setUploadAdCopy(e.target.value)}
                placeholder="Optional companion ad copy"
                aria-label="Optional companion ad copy"
                className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)]"
              />
              <input
                type="text"
                value={uploadCta}
                onChange={(e) => setUploadCta(e.target.value)}
                placeholder="Optional CTA label (e.g. Shop Now)"
                aria-label="Optional CTA label"
                className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)]"
              />
            </div>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                const dropped = e.dataTransfer.files?.[0];
                if (dropped) {
                  void handleUploadFile(dropped);
                }
              }}
              className={`flex flex-col items-center justify-center rounded-lg border border-dashed px-4 py-6 text-center transition-colors ${
                isDragging
                  ? "border-[var(--accent-primary)] bg-[var(--accent-tint)]"
                  : "border-[var(--border-strong)] bg-[var(--bg-subtle)]/40 hover:border-[var(--ink-muted)]"
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".png,.jpg,.jpeg,.webp,.mp4,image/png,image/jpeg,image/webp,video/mp4"
                className="hidden"
                onChange={(e) => {
                  const picked = e.target.files?.[0];
                  if (picked) {
                    void handleUploadFile(picked);
                  }
                  e.target.value = "";
                }}
              />

              {uploading ? (
                <div className="flex items-center gap-2 text-[var(--accent-primary)]">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span className="font-medium">Uploading &amp; inspecting creative…</span>
                </div>
              ) : (
                <>
                  <UploadCloud className="h-5 w-5 text-[var(--accent-primary)]" />
                  <p className="mt-2 font-medium text-[var(--ink-primary)]">
                    Drop an image or MP4 video here
                  </p>
                  <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
                    PNG, JPG, WebP, or MP4 up to 20 MB
                  </p>
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="mt-3 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
                  >
                    Choose File
                  </button>
                </>
              )}
            </div>

            {uploadError && (
              <div
                role="alert"
                className={`flex items-start gap-2 rounded-lg border p-3 text-xs ${
                  uploadRateLimited
                    ? "border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] text-[var(--state-warn-fg)]"
                    : "border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] text-[var(--state-fail-fg)]"
                }`}
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{uploadError}</span>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
