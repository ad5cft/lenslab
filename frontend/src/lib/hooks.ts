"use client";

import * as React from "react";

export function useAsync<T>() {
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [data, setData] = React.useState<T | null>(null);

  const execute = React.useCallback(async (task: () => Promise<T>): Promise<T | null> => {
    setLoading(true);
    setError(null);
    try {
      const value = await task();
      setData(value);
      return value;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  const clear = React.useCallback(() => {
    setError(null);
    setData(null);
  }, []);

  return { loading, error, data, setData, setError, execute, clear };
}

export function parseJsonObject<T = Record<string, unknown>>(
  text: string,
  label = "JSON",
): { value: T | null; error: string | null } {
  const trimmed = text.trim();
  if (!trimmed) return { value: {} as T, error: null };
  try {
    const parsed = JSON.parse(trimmed);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      return { value: null, error: `${label} must be a JSON object` };
    }
    return { value: parsed as T, error: null };
  } catch (error) {
    return { value: null, error: `${label}: ${error instanceof Error ? error.message : String(error)}` };
  }
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
