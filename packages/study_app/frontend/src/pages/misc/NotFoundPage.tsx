import { PageLayout } from "../../components/common/PageScaffold";
import { notFoundPageMetadata } from "../../pageMetadata";

export function NotFoundPage() {
  const page = notFoundPageMetadata();
  return <PageLayout title={page.title} description={page.description} />;
}
