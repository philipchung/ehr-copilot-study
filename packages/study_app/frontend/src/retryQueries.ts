type RetryableQuery = {
  refetch: () => Promise<unknown>;
};

export async function retryQueries(...queries: Array<RetryableQuery | null | undefined>) {
  await Promise.all(
    queries
      .filter((query): query is RetryableQuery => Boolean(query))
      .map((query) => query.refetch()),
  );
}
