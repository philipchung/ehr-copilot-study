import { ChevronLeftIcon, ChevronRightIcon } from "../Icons";

export function TablePagination(props: {
  currentPage: number;
  pageSize: number;
  totalItems: number;
  onPrevious: () => void;
  onNext: () => void;
  compact?: boolean;
}) {
  const totalPages = Math.max(1, Math.ceil(props.totalItems / props.pageSize));
  const start = props.totalItems === 0 ? 0 : (props.currentPage - 1) * props.pageSize + 1;
  const end = props.totalItems === 0 ? 0 : Math.min(props.currentPage * props.pageSize, props.totalItems);

  return (
    <div className={`${props.compact ? "table-pagination table-pagination-compact" : "page-card table-pagination"}`}>
      <span className="panel-context-label">
        Showing {start}-{end} of {props.totalItems}
      </span>
      <div className="table-pagination-actions">
        <button
          type="button"
          className="page-nav-button"
          disabled={props.currentPage <= 1}
          aria-label="Previous page"
          onClick={props.onPrevious}
        >
          <ChevronLeftIcon />
        </button>
        <span className="panel-context-label">
          Page {props.currentPage} of {totalPages}
        </span>
        <button
          type="button"
          className="page-nav-button"
          disabled={props.currentPage >= totalPages}
          aria-label="Next page"
          onClick={props.onNext}
        >
          <ChevronRightIcon />
        </button>
      </div>
    </div>
  );
}
