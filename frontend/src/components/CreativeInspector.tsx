"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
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
      aria-label="Multimodal creative inspector"
      className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80"
    >
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <Eye className="h-4 w-4 text-indigo-500" />
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Multimodal Creative Inspector
          </h2>
        </div>
        <span className="text-[11px] text-slate-500 dark:text-slate-400">
          Images &amp; MP4 videos served directly via{" "}
          <code className="font-mono">/api/v1/media</code>
        </span>
      </div>

      {/* Ad & Upload Selector Tabs */}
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
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                active
                  ? "border-indigo-600 bg-indigo-600 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {isVid ? <Film className="h-3.5 w-3.5" /> : <ImageIcon className="h-3.5 w-3.5" />}
              <span className="font-mono">{ad.ad_id}</span>
              {ad.is_peer && (
                <span
                  className={`rounded px-1 py-0.5 text-[10px] ${
                    active
                      ? "bg-white/20 text-white"
                      : "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300"
                  }`}
                >
                  peer
                </span>
              )}
              {hasInspection && (
                <Sparkles
                  className={`h-3 w-3 ${active ? "text-white" : "text-emerald-500"}`}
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
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                active
                  ? "border-emerald-600 bg-emerald-600 text-white"
                  : "border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-200"
              }`}
            >
              <UploadCloud className="h-3.5 w-3.5" />
              <span className="max-w-[140px] truncate">{up.original_filename}</span>
            </button>
          );
        })}
      </div>

      {/* Media Viewer + Structured Findings */}
      {(selectedAd || selectedUpload) && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left: Image or Video Player */}
          <div className="space-y-3 lg:col-span-5">
            <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-950 dark:border-slate-800">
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
                <div className="flex h-48 items-center justify-center text-xs text-slate-400">
                  No media file path available
                </div>
              )}
            </div>

            {/* Ad Metadata / Copy */}
            {selectedAd && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-slate-900 dark:text-white">
                    {selectedAd.brand} ({selectedAd.ad_source})
                  </span>
                  {selectedAd.cta && (
                    <span className="rounded-md bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200">
                      CTA: {selectedAd.cta}
                    </span>
                  )}
                </div>
                {selectedAd.ad_copy && (
                  <p className="mt-2 leading-relaxed text-slate-700 dark:text-slate-300">
                    “{selectedAd.ad_copy}”
                  </p>
                )}
              </div>
            )}

            {/* Video Segment Metrics (always visible from CaseContextResponse when present) */}
            {activeSegments.length > 0 && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60">
                <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Video Retention &amp; CTA Segments (click timestamp to seek)
                </p>
                <div className="space-y-1.5">
                  {activeSegments.map((seg) => {
                    const start = msToMmSs(seg.segment_start_ms);
                    const end = msToMmSs(seg.segment_end_ms);
                    const label = `${start}–${end}`;
                    const isSeekingThis = activeSeekLabel === label;
                    return (
                      <div
                        key={seg.segment_report_id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-900"
                      >
                        <button
                          type="button"
                          onClick={() => seekVideoTo(start, label)}
                          className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-mono text-[11px] font-semibold transition ${
                            isSeekingThis
                              ? "bg-indigo-600 text-white"
                              : "bg-indigo-50 text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-950 dark:text-indigo-300"
                          }`}
                        >
                          <Play className="h-2.5 w-2.5 fill-current" />
                          {label}
                        </button>
                        <div className="font-mono text-[11px] text-slate-600 dark:text-slate-300">
                          {seg.retention_pct !== null && seg.retention_pct !== undefined
                            ? `${seg.retention_pct}% ret`
                            : ""}{" "}
                          {seg.cta_clicks_per_100_starts !== null &&
                          seg.cta_clicks_per_100_starts !== undefined
                            ? `· ${seg.cta_clicks_per_100_starts} CTA/100`
                            : ""}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Right: Gemini Structured Findings & Clickable Timestamps */}
          <div className="space-y-3 lg:col-span-7">
            {activeInspection ? (
              <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-950/60">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900 dark:text-white">
                    <Sparkles className="h-4 w-4 text-indigo-500" />
                    Gemini Multimodal Findings ({activeInspection.inspection.media_kind})
                  </span>
                  <div className="flex items-center gap-1.5">
                    {activeInspection.model && (
                      <span className="rounded bg-slate-200 px-2 py-0.5 font-mono text-[10px] dark:bg-slate-800">
                        {activeInspection.model}
                      </span>
                    )}
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                        activeInspection.cacheHit
                          ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300"
                          : "border-indigo-300 bg-indigo-50 text-indigo-800 dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-300"
                      }`}
                    >
                      <Zap className="h-2.5 w-2.5" />
                      {activeInspection.cacheHit ? "cache_hit" : "live_vision"}
                    </span>
                  </div>
                </div>

                <p className="leading-relaxed text-slate-700 dark:text-slate-300">
                  {activeInspection.inspection.concise_summary}
                </p>

                <div className="flex flex-wrap gap-2">
                  <span className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] dark:border-slate-700 dark:bg-slate-900">
                    <Languages className="h-3 w-3 text-slate-400" />
                    Language: <strong>{activeInspection.inspection.creative_language}</strong>
                  </span>
                  {activeInspection.inspection.visible_cta && (
                    <span className="inline-flex items-center gap-1 rounded-md border border-emerald-300/80 bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300">
                      <CheckCircle2 className="h-3 w-3" />
                      Visible CTA: {activeInspection.inspection.visible_cta}
                    </span>
                  )}
                </div>

                {(activeInspection.inspection.visible_headlines_and_text ?? []).length > 0 && (
                  <div>
                    <p className="mb-1 flex items-center gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                      <MessageSquareText className="h-3 w-3" />
                      Visible On-Screen Text &amp; Headlines
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {activeInspection.inspection.visible_headlines_and_text?.map((txt, idx) => (
                        <span
                          key={idx}
                          className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                        >
                          {txt}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {activeInspection.inspection.audio_or_voiceover_summary && (
                  <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900">
                    <Volume2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-indigo-500" />
                    <p className="text-[11px] text-slate-700 dark:text-slate-300">
                      {activeInspection.inspection.audio_or_voiceover_summary}
                    </p>
                  </div>
                )}

                {/* Timestamped Video Scenes */}
                {(activeInspection.inspection.timestamped_scenes ?? []).length > 0 && (
                  <div className="space-y-2">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                      Timestamped Scenes (click badge to seek video)
                    </p>
                    <div className="space-y-2">
                      {activeInspection.inspection.timestamped_scenes?.map((scene, idx) => {
                        const label = `${scene.start_mm_ss}–${scene.end_mm_ss}`;
                        const isSeeking = activeSeekLabel === label;
                        return (
                          <div
                            key={idx}
                            className="rounded-lg border border-slate-200 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900"
                          >
                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                onClick={() => seekVideoTo(scene.start_mm_ss, label)}
                                disabled={!isVideo}
                                className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-mono text-[11px] font-semibold transition disabled:opacity-60 ${
                                  isSeeking
                                    ? "bg-indigo-600 text-white"
                                    : "bg-indigo-50 text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-950 dark:text-indigo-300"
                                }`}
                              >
                                <Play className="h-2.5 w-2.5 fill-current" />
                                {label}
                              </button>
                              {scene.cta_visible && (
                                <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                                  CTA: {scene.cta_visible}
                                </span>
                              )}
                            </div>
                            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-700 dark:text-slate-300">
                              {scene.description}
                            </p>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Segment Window Analysis lines */}
                {(activeInspection.inspection.segment_window_analysis ?? []).length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                      Segment Window Analysis
                    </p>
                    {activeInspection.inspection.segment_window_analysis?.map((line, idx) => {
                      const tsMatch = line.match(TIMESTAMP_RE);
                      return (
                        <div
                          key={idx}
                          className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white p-2 text-[11px] dark:border-slate-800 dark:bg-slate-900"
                        >
                          {tsMatch && isVideo && (
                            <button
                              type="button"
                              onClick={() => seekVideoTo(tsMatch[1], tsMatch[1])}
                              className="shrink-0 rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-950 dark:text-indigo-300"
                            >
                              ▶ {tsMatch[1]}
                            </button>
                          )}
                          <span className="text-slate-700 dark:text-slate-300">{line}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/70 p-4 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-950/40 dark:text-slate-400">
                <p className="font-medium text-slate-700 dark:text-slate-300">
                  No Gemini creative inspection cached in trace for this ad yet.
                </p>
                <p className="mt-1">
                  Run the Spend Agent (when the case asks about visual/video details) or upload a
                  creative below to inspect it directly with{" "}
                  <code className="font-mono">POST /api/v1/media/upload</code>.
                </p>
              </div>
            )}

            {/* Plan Creative Recommendations */}
            {activeRecommendations.length > 0 && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-950/60">
                <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Agent Creative Recommendations ({activeRecommendations.length})
                </p>
                <div className="space-y-2">
                  {activeRecommendations.map((rec, idx) => {
                    const tsMatch = rec.reference?.match(TIMESTAMP_RE);
                    return (
                      <div
                        key={idx}
                        className="rounded-lg border border-slate-200 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-slate-900 dark:text-white">
                            {rec.element}
                            {rec.ad_variant_id ? ` (${rec.ad_variant_id})` : ""}
                          </span>
                          {rec.reference && tsMatch && isVideo ? (
                            <button
                              type="button"
                              onClick={() => seekVideoTo(tsMatch[1], rec.reference ?? tsMatch[1])}
                              className="inline-flex items-center gap-1 rounded bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-950 dark:text-indigo-300"
                            >
                              <Play className="h-2.5 w-2.5 fill-current" />
                              {rec.reference}
                            </button>
                          ) : rec.reference ? (
                            <span className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
                              {rec.reference}
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-slate-700 dark:text-slate-300">
                          {rec.proposed_change}
                        </p>
                        {rec.reason && (
                          <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                            {rec.reason}
                          </p>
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

      {/* Drag-and-Drop Upload Zone */}
      <div className="border-t border-slate-200 pt-4 dark:border-slate-800">
        <div className="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
          <input
            type="text"
            value={uploadAdId}
            onChange={(e) => setUploadAdId(e.target.value)}
            placeholder="Optional ad_id (e.g. ad_test_01)"
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          />
          <input
            type="text"
            value={uploadAdCopy}
            onChange={(e) => setUploadAdCopy(e.target.value)}
            placeholder="Optional companion ad copy"
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          />
          <input
            type="text"
            value={uploadCta}
            onChange={(e) => setUploadCta(e.target.value)}
            placeholder="Optional CTA label (e.g. Shop Now)"
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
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
          className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-6 text-center text-xs transition ${
            isDragging
              ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/40"
              : "border-slate-300 bg-slate-50/60 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-950/40"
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
            <div className="flex items-center gap-2 text-indigo-600 dark:text-indigo-400">
              <Loader2 className="h-5 w-5 animate-spin" />
              <span className="font-medium">
                Uploading &amp; running multimodal inspection…
              </span>
            </div>
          ) : (
            <>
              <UploadCloud className="h-6 w-6 text-indigo-500" />
              <p className="mt-2 font-medium text-slate-800 dark:text-slate-200">
                Drag and drop a creative image or MP4 video here
              </p>
              <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                Supports PNG, JPG, WebP, or MP4 up to 20 MB via{" "}
                <code className="font-mono">POST /api/v1/media/upload</code>
              </p>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="mt-3 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                Choose File
              </button>
            </>
          )}
        </div>

        {uploadError && (
          <div
            role="alert"
            className={`mt-3 flex items-start gap-2 rounded-xl border p-3 text-xs ${
              uploadRateLimited
                ? "border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200"
                : "border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-500/40 dark:bg-rose-950/50 dark:text-rose-200"
            }`}
          >
            <AlertCircle
              className={`mt-0.5 h-4 w-4 shrink-0 ${
                uploadRateLimited
                  ? "text-amber-600 dark:text-amber-400"
                  : "text-rose-600 dark:text-rose-400"
              }`}
            />
            <span>{uploadError}</span>
          </div>
        )}
      </div>
    </section>
  );
}
