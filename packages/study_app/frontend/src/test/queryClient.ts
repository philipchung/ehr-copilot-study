import { QueryClient, type QueryClientConfig } from "@tanstack/react-query";

const trackedQueryClients = new Set<QueryClient>();

export function createTestQueryClient(config: QueryClientConfig = {}) {
  const queryClient = new QueryClient({
    ...config,
    defaultOptions: {
      ...config.defaultOptions,
      mutations: {
        retry: false,
        gcTime: Infinity,
        ...config.defaultOptions?.mutations,
      },
      queries: {
        retry: false,
        gcTime: Infinity,
        ...config.defaultOptions?.queries,
      },
    },
  });

  trackedQueryClients.add(queryClient);
  return queryClient;
}

export async function cleanupTestQueryClients() {
  await Promise.all(
    Array.from(trackedQueryClients, (queryClient) => queryClient.cancelQueries()),
  );
  trackedQueryClients.forEach((queryClient) => {
    queryClient.clear();
  });
  trackedQueryClients.clear();
}
