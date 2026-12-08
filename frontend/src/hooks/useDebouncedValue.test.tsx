import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useDebouncedValue } from "./useDebouncedValue";

afterEach(() => { vi.useRealTimers(); });

describe("useDebouncedValue", () => {
  it("holds the old value until the input has been still for the delay", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ v }) => useDebouncedValue(v, 300), { initialProps: { v: "a" } });
    expect(result.current).toBe("a");
    rerender({ v: "ab" });
    act(() => { vi.advanceTimersByTime(299); });
    expect(result.current).toBe("a");
    act(() => { vi.advanceTimersByTime(1); });
    expect(result.current).toBe("ab");
  });

  it("restarts the wait on every change, so only the last value is used", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ v }) => useDebouncedValue(v, 300), { initialProps: { v: "" } });
    for (const v of ["a", "ab", "abc"]) { rerender({ v }); act(() => { vi.advanceTimersByTime(200); }); }
    expect(result.current).toBe("");
    act(() => { vi.advanceTimersByTime(300); });
    expect(result.current).toBe("abc");
  });
});
