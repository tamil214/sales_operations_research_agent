import { useDocuments } from "../api/queries";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";

/** Documents route: TanStack Query-backed list from GET /documents. */
export function DocumentsPage() {
  const documents = useDocuments();

  return (
    <Card title="Documents">
      {documents.isPending ? (
        <div className="space-y-2">
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-4 w-1/2" />
        </div>
      ) : documents.isError ? (
        <EmptyState
          title="Could not load documents"
          description={documents.error.message}
        />
      ) : documents.data.length === 0 ? (
        <EmptyState
          title="No documents yet"
          description="Run POST /ingest on the API to load the corpus."
        />
      ) : (
        <ul className="text-sm text-gray-600 space-y-1">
          {documents.data.map((doc) => (
            <li key={doc.id}>
              <span className="font-medium text-text">{doc.title}</span>{" "}
              <span className="text-gray-400">({doc.id})</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
