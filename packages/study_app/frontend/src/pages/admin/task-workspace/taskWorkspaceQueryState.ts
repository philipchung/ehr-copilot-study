export function queryHasHardError(query: { data?: unknown; isError: boolean }) {
  return query.isError && query.data === undefined;
}
