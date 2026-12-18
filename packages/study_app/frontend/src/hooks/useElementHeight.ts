import { useLayoutEffect, useState } from "react";

export function useElementHeight<TElement extends HTMLElement>() {
  const [element, setElement] = useState<TElement | null>(null);
  const [height, setHeight] = useState(0);

  useLayoutEffect(() => {
    if (!element) {
      setHeight((current) => (current === 0 ? current : 0));
      return;
    }

    const updateHeight = () => {
      const nextHeight = Math.round(element.getBoundingClientRect().height);
      setHeight((current) => (current === nextHeight ? current : nextHeight));
    };

    updateHeight();
    const observer = new ResizeObserver(updateHeight);
    observer.observe(element);
    window.addEventListener("resize", updateHeight);

    return () => {
      observer.disconnect();
      window.removeEventListener("resize", updateHeight);
    };
  }, [element]);

  return {
    ref: setElement,
    height,
  };
}
