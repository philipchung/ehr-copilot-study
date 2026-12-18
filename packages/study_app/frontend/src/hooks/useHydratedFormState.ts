import { type SetStateAction, useCallback, useEffect, useState } from "react";

import { stableJsonEqual } from "../stableJson";

type HydratedFormStateOptions<TValue> = {
  isEqual?: (left: TValue | null, right: TValue | null) => boolean;
};

function defaultIsEqual<TValue>(left: TValue | null, right: TValue | null) {
  return stableJsonEqual(left, right);
}

export function useHydratedFormState<TValue>(
  source: TValue | null,
  options?: HydratedFormStateOptions<TValue>,
) {
  const isEqual = options?.isEqual ?? defaultIsEqual<TValue>;
  const [state, setState] = useState<{
    value: TValue | null;
    baseline: TValue | null;
  }>(() => ({ value: source, baseline: source }));

  useEffect(() => {
    setState((current) => {
      const isDirty = !isEqual(current.value, current.baseline);

      if (source === null) {
        if (isDirty) {
          return current;
        }
        return current.value === null && current.baseline === null
          ? current
          : { value: null, baseline: null };
      }

      if (isDirty) {
        return isEqual(current.baseline, source)
          ? current
          : { value: current.value, baseline: source };
      }

      return isEqual(current.value, source) && isEqual(current.baseline, source)
        ? current
        : { value: source, baseline: source };
    });
  }, [isEqual, source]);

  const setValue = useCallback(
    (next: SetStateAction<TValue | null>) => {
      setState((current) => {
        const resolved =
          typeof next === "function"
            ? (next as (current: TValue | null) => TValue | null)(current.value)
            : next;
        return {
          value: resolved,
          baseline: current.baseline,
        };
      });
    },
    [],
  );

  const replaceFromSource = useCallback((next: TValue | null) => {
    setState({ value: next, baseline: next });
  }, []);

  return {
    baselineValue: state.baseline,
    value: state.value,
    setValue,
    isDirty: !isEqual(state.value, state.baseline),
    replaceFromSource,
  };
}
