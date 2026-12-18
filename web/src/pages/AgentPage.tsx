import { useState } from "react";

import { AgentPanel } from "../components/AgentPanel";
import { GraphAgentPanel } from "../components/GraphAgentPanel";
import { TeamAgentPanel } from "../components/TeamAgentPanel";

type Tab = "react" | "graph" | "team";

/** Agent page: ReAct v1, LangGraph v2, and the Day 16 team (v3). */
export function AgentPage() {
  const [tab, setTab] = useState<Tab>("react");
  const tabs: { id: Tab; label: string }[] = [
    { id: "react", label: "ReAct (v1)" },
    { id: "graph", label: "LangGraph (v2)" },
    { id: "team", label: "Team (v3)" },
  ];
  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <div className="flex gap-2" role="tablist" aria-label="Agent version">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              tab === t.id
                ? "bg-primary text-white"
                : "bg-surface text-text border border-gray-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === "react" ? (
        <AgentPanel />
      ) : tab === "graph" ? (
        <GraphAgentPanel />
      ) : (
        <TeamAgentPanel />
      )}
    </div>
  );
}
