import { GroundedChatPanel } from "../components/GroundedChatPanel";
import { StreamingChatPanel } from "../components/StreamingChatPanel";

/** Chat route: grounded Q&A with citations + free-text streaming chat. */
export function ChatPage() {
  return (
    <div className="space-y-6">
      <h2 className="text-lg font-semibold text-text">Chat</h2>
      <GroundedChatPanel title="Grounded Q&A (from your documents)" />
      <StreamingChatPanel title="Sales Ops Research" />
    </div>
  );
}
