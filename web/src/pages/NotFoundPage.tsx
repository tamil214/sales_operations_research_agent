import { Link } from "react-router-dom";

import { Button } from "../components/Button";
import { Card } from "../components/Card";

export function NotFoundPage() {
  return (
    <Card title="Page not found">
      <p className="text-sm text-gray-600 mb-4">The page you are looking for does not exist.</p>
      <Link to="/">
        <Button variant="secondary">Back to home</Button>
      </Link>
    </Card>
  );
}
