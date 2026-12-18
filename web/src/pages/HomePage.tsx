import { Link } from "react-router-dom";

import { Badge } from "../components/Badge";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { MessageBubble } from "../components/MessageBubble";
import { Skeleton } from "../components/Skeleton";

/** Landing page: component showcase + quick links. */
export function HomePage() {
  return (
    <div className="space-y-6">
      <Card title="Component showcase">
        <div className="flex flex-wrap gap-2 mb-4">
          <Button variant="primary">Primary</Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="danger">Danger</Button>
          <Button variant="ghost">Ghost</Button>
        </div>
        <div className="flex gap-2 mb-4">
          <Badge variant="success">Active</Badge>
          <Badge variant="warning">Pending</Badge>
          <Badge variant="error">Failed</Badge>
          <Badge variant="info">New</Badge>
        </div>
        <MessageBubble role="user" content="Why is my VPN dropping?" />
        <MessageBubble
          role="assistant"
          content="Check the gateway logs and recent certificate renewals."
          citations={["DOC-1042"]}
        />
        <div className="mt-4">
          <Skeleton className="h-4 w-1/2" />
        </div>
      </Card>

      <Card title="Get started">
        <div className="flex gap-3">
          <Link to="/chat">
            <Button variant="primary">Open chat</Button>
          </Link>
          <Link to="/documents">
            <Button variant="secondary">Browse documents</Button>
          </Link>
        </div>
      </Card>
    </div>
  );
}
