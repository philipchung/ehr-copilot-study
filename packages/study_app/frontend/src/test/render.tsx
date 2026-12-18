import { QueryClientProvider, type QueryClient, type QueryClientConfig } from "@tanstack/react-query";
import {
  render,
  renderHook,
  type RenderHookOptions,
  type RenderOptions,
} from "@testing-library/react";
import type { PropsWithChildren, ReactElement } from "react";

import { createTestQueryClient } from "./queryClient";

type QueryClientRenderOptions = Omit<RenderOptions, "wrapper"> & {
  queryClient?: QueryClient;
  queryClientConfig?: QueryClientConfig;
};

type QueryClientRenderHookOptions<Props> = Omit<
  RenderHookOptions<Props>,
  "wrapper"
> & {
  queryClient?: QueryClient;
  queryClientConfig?: QueryClientConfig;
};

function createQueryClientWrapper(queryClient: QueryClient) {
  return function QueryClientWrapper({ children }: PropsWithChildren) {
    return (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
  };
}

export function renderWithQueryClient(
  ui: ReactElement,
  options: QueryClientRenderOptions = {},
) {
  const {
    queryClient = createTestQueryClient(options.queryClientConfig),
    queryClientConfig: _queryClientConfig,
    ...renderOptions
  } = options;

  return {
    queryClient,
    ...render(ui, {
      wrapper: createQueryClientWrapper(queryClient),
      ...renderOptions,
    }),
  };
}

export function renderHookWithQueryClient<Result, Props>(
  callback: (initialProps: Props) => Result,
  options: QueryClientRenderHookOptions<Props> = {},
) {
  const {
    queryClient = createTestQueryClient(options.queryClientConfig),
    queryClientConfig: _queryClientConfig,
    ...renderHookOptions
  } = options;

  return {
    queryClient,
    ...renderHook(callback, {
      wrapper: createQueryClientWrapper(queryClient),
      ...renderHookOptions,
    }),
  };
}
