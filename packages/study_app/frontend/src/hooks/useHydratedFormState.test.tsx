import { StrictMode } from "react";
import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useHydratedFormState } from "./useHydratedFormState";

describe("useHydratedFormState", () => {
  it("rehydrates when the source changes while the form is pristine", () => {
    type FormState = {
      enabled: boolean;
      directory: string;
    };

    const { result, rerender } = renderHook(
      ({ source }: { source: FormState | null }) => useHydratedFormState(source),
      {
        initialProps: {
          source: { enabled: true, directory: "/exports" },
        },
      },
    );

    rerender({
      source: { enabled: false, directory: "/backups" },
    });

    expect(result.current.value).toEqual({
      enabled: false,
      directory: "/backups",
    });
    expect(result.current.baselineValue).toEqual({
      enabled: false,
      directory: "/backups",
    });
    expect(result.current.isDirty).toBe(false);
  });

  it("keeps local edits when a refetch lands before save", () => {
    type FormState = {
      enabled: boolean;
      directory: string;
    };

    const { result, rerender } = renderHook(
      ({ source }: { source: FormState | null }) => useHydratedFormState(source),
      {
        initialProps: {
          source: { enabled: true, directory: "/exports" },
        },
      },
    );

    act(() => {
      result.current.setValue((current) =>
        current
          ? {
              ...current,
              directory: "/local-edits",
            }
          : current,
      );
    });

    rerender({
      source: { enabled: false, directory: "/server-refetch" },
    });

    expect(result.current.value).toEqual({
      enabled: true,
      directory: "/local-edits",
    });
    expect(result.current.baselineValue).toEqual({
      enabled: false,
      directory: "/server-refetch",
    });
    expect(result.current.isDirty).toBe(true);
  });

  it("becomes clean when a local edit converges with the latest source", () => {
    const { result, rerender } = renderHook(
      ({ source }: { source: string | null }) => useHydratedFormState(source),
      { initialProps: { source: "A" } },
    );

    act(() => {
      result.current.setValue("B");
    });

    rerender({ source: "C" });

    expect(result.current.value).toBe("B");
    expect(result.current.baselineValue).toBe("C");
    expect(result.current.isDirty).toBe(true);

    act(() => {
      result.current.setValue("C");
    });

    expect(result.current.value).toBe("C");
    expect(result.current.baselineValue).toBe("C");
    expect(result.current.isDirty).toBe(false);
  });

  it("preserves dirty edits and their baseline while the source is null", () => {
    const { result, rerender } = renderHook(
      ({ source }: { source: string | null }) => useHydratedFormState(source),
      { initialProps: { source: "server" as string | null } },
    );

    act(() => {
      result.current.setValue("local");
    });

    rerender({ source: null });

    expect(result.current.value).toBe("local");
    expect(result.current.baselineValue).toBe("server");
    expect(result.current.isDirty).toBe(true);
  });

  it("accepts a saved server response as the new clean baseline", () => {
    type GoalState = {
      component_1_goal_cases: number;
      component_2_goal_cases: number;
    };

    const { result, rerender } = renderHook(
      ({ source }: { source: GoalState | null }) => useHydratedFormState(source),
      {
        initialProps: {
          source: {
            component_1_goal_cases: 250,
            component_2_goal_cases: 60,
          },
        },
      },
    );

    act(() => {
      result.current.setValue((current) =>
        current
          ? {
              ...current,
              component_1_goal_cases: 300,
            }
          : current,
      );
    });

    act(() => {
      result.current.replaceFromSource({
        component_1_goal_cases: 300,
        component_2_goal_cases: 60,
      });
    });

    rerender({
      source: {
        component_1_goal_cases: 300,
        component_2_goal_cases: 60,
      },
    });

    expect(result.current.value).toEqual({
      component_1_goal_cases: 300,
      component_2_goal_cases: 60,
    });
    expect(result.current.baselineValue).toEqual({
      component_1_goal_cases: 300,
      component_2_goal_cases: 60,
    });
    expect(result.current.isDirty).toBe(false);
  });

  it("treats semantically identical object updates as clean even when key order differs", () => {
    type FormState = {
      filters: {
        mode: string;
        view: string;
      };
    };

    const { result } = renderHook(() =>
      useHydratedFormState<FormState>({
        filters: {
          mode: "live",
          view: "cases",
        },
      }),
    );

    act(() => {
      result.current.setValue({
        filters: {
          view: "cases",
          mode: "live",
        },
      });
    });

    expect(result.current.value).toEqual({
      filters: {
        view: "cases",
        mode: "live",
      },
    });
    expect(result.current.isDirty).toBe(false);
  });

  it("uses a custom equality function for dirty state and hydration", () => {
    const isEqual = (left: string | null, right: string | null) =>
      left?.toLowerCase() === right?.toLowerCase();
    const { result, rerender } = renderHook(
      ({ source }: { source: string | null }) =>
        useHydratedFormState(source, { isEqual }),
      { initialProps: { source: "Server" } },
    );

    act(() => {
      result.current.setValue("server");
    });

    expect(result.current.isDirty).toBe(false);

    rerender({ source: "SERVER" });

    expect(result.current.value).toBe("server");
    expect(result.current.baselineValue).toBe("Server");
    expect(result.current.isDirty).toBe(false);
  });

  it("keeps state consistent in StrictMode", () => {
    const { result, rerender } = renderHook(
      ({ source }: { source: string | null }) => useHydratedFormState(source),
      {
        initialProps: { source: "A" },
        wrapper: StrictMode,
      },
    );

    act(() => {
      result.current.setValue((current) => `${current ?? ""} local`);
    });

    rerender({ source: "B" });

    expect(result.current.value).toBe("A local");
    expect(result.current.baselineValue).toBe("B");
    expect(result.current.isDirty).toBe(true);

    act(() => {
      result.current.replaceFromSource("saved");
    });

    expect(result.current.value).toBe("saved");
    expect(result.current.baselineValue).toBe("saved");
    expect(result.current.isDirty).toBe(false);
  });
});
