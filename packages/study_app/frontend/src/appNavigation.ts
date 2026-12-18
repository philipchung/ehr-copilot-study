type InternalHrefNavigator = (options: { href: string }) => Promise<unknown>;

export function toSameOriginInternalHref(href: string): string | null {
  try {
    const url = new URL(href, window.location.origin);
    if (url.origin !== window.location.origin || !url.pathname.startsWith("/")) {
      return null;
    }
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return null;
  }
}

export async function navigateSameOriginAppHref(args: {
  href: string;
  navigate: InternalHrefNavigator;
}): Promise<boolean> {
  const internalHref = toSameOriginInternalHref(args.href);
  if (!internalHref) {
    return false;
  }
  try {
    await args.navigate({ href: internalHref });
  } catch {
    window.location.assign(internalHref);
  }
  return true;
}
