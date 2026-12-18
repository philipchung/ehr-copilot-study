import { useEffect } from "react";

export function useTutorialPreviewReset(options: {
  isAuthenticated: boolean;
  isLoading: boolean;
  previewKey: string;
  previewRef: React.RefObject<HTMLDivElement | null>;
}) {
  useEffect(() => {
    if (options.isLoading || !options.isAuthenticated) {
      return;
    }
    const preview = options.previewRef.current;
    if (!preview) {
      return;
    }
    const previewScroll = preview.querySelector<HTMLElement>(".tutorial-preview-page");
    previewScroll?.scrollTo?.({ top: 0, behavior: "auto" });
    if (previewScroll) {
      previewScroll.scrollTop = 0;
    }
    preview.querySelectorAll<HTMLElement>(".page-layout-body").forEach((container) => {
      container.scrollTop = 0;
      container.scrollTo?.({ top: 0, behavior: "auto" });
    });
  }, [options.isAuthenticated, options.isLoading, options.previewKey, options.previewRef]);
}
