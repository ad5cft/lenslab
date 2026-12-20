"use client";

import type { ErrorEnvelope } from "./types";

const DEFAULT_BASE = process.env.NEXT_PUBLIC_LENSLAB_API_URL || "http://localhost:8000";
const BASE_KEY = "lenslab.apiBaseUrl";
const API_KEY = "lenslab.apiKey";

export class ApiError extends Error {
  status: number;
  code: string;
  details?: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function getApiBase(): string {
  if (typeof window === "undefined") return DEFAULT_BASE;
  return window.localStorage.getItem(BASE_KEY) || DEFAULT_BASE;
}

export function setApiBase(value: string): void {
  if (typeof window === "undefined") return;
  const cleaned = value.trim().replace(/\/+$/, "");
  if (cleaned) window.localStorage.setItem(BASE_KEY, cleaned);
  else window.localStorage.removeItem(BASE_KEY);
}

export function getApiKey(): string {
  if (typeof window === "undefined") return process.env.NEXT_PUBLIC_LENSLAB_API_KEY || "";
  return window.localStorage.getItem(API_KEY) || process.env.NEXT_PUBLIC_LENSLAB_API_KEY || "";
}

export function setApiKey(value: string): void {
  if (typeof window === "undefined") return;
  const cleaned = value.trim();
  if (cleaned) window.localStorage.setItem(API_KEY, cleaned);
  else window.localStorage.removeItem(API_KEY);
}

type QueryValue = string | number | boolean | null | undefined;

export function apiUrl(path: string, query?: Record<string, QueryValue>): string {
  const base = getApiBase().replace(/\/+$/, "");
  const url = new URL(path.startsWith("http") ? path : `${base}${path}`);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }
  }
  return url.toString();
}

export async function api<T = unknown>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    formData?: FormData;
    query?: Record<string, QueryValue>;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const key = getApiKey();
  if (key) headers["X-API-Key"] = key;
  let payload: BodyInit | undefined;
  if (options.formData) {
    payload = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(options.body);
  }
  let response: Response;
  try {
    response = await fetch(apiUrl(path, options.query), {
      method: options.method || (payload ? "POST" : "GET"),
      headers,
      body: payload,
      signal: options.signal,
      cache: "no-store",
    });
  } catch (error) {
    throw new ApiError(
      0,
      "network_error",
      `Could not reach LensLab at ${getApiBase()}. Is the API running?`,
      error instanceof Error ? error.message : String(error),
    );
  }
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }
  if (!response.ok) {
    const envelope = parsed as Partial<ErrorEnvelope> | null;
    const error = envelope && typeof envelope === "object" && "error" in envelope ? envelope.error : null;
    if (error && typeof error === "object") {
      throw new ApiError(
        response.status,
        String(error.code || "http_error"),
        String(error.message || `Request failed with status ${response.status}`),
        (error as { details?: unknown }).details,
      );
    }
    throw new ApiError(
      response.status,
      "http_error",
      typeof parsed === "string" && parsed ? parsed : `Request failed with status ${response.status}`,
      parsed,
    );
  }
  return parsed as T;
}

export async function downloadArtifact(path: string, filename: string): Promise<void> {
  const headers: Record<string, string> = {};
  const key = getApiKey();
  if (key) headers["X-API-Key"] = key;
  const response = await fetch(apiUrl(path), { headers, cache: "no-store" });
  if (!response.ok) {
    throw new ApiError(response.status, "download_failed", `Download failed with status ${response.status}`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
