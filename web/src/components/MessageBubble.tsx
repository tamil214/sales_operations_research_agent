import { Badge } from "./Badge";

export type MessageRole = "user" | "assistant";

export interface MessageBubbleProps {
  role: MessageRole;
  content: string;
  citations?: string[];
  className?: string;
}

export function MessageBubble({
  role,
  content,
  citations = [],
  className = "",
}: MessageBubbleProps) {
  const isUser = role === "user";
  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"} mb-3 ${className}`}>
      <div
        className={`max-w-[75%] rounded-lg px-4 py-2 ${
          isUser ? "bg-primary text-white" : "bg-surface border border-gray-200 text-text"
        }`}
      >
        <p className="text-sm whitespace-pre-wrap">{content}</p>
        {citations.length > 0 ? (
          <div className="mt-2 flex gap-1 flex-wrap">
            {citations.map((citation) => (
              <Badge key={citation} variant="info">
                {citation}
              </Badge>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}
