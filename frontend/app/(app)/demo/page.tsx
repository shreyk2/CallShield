"use client";

import { CallPhone } from "@/components/CallPhone";
import { AgentDashboard } from "@/components/AgentDashboard";

// Live Demo: talk on the phone (left) and watch the agent dashboard react (right).
// No extra wiring: CallPhone saves the session id to localStorage and the
// dashboard picks it up, the same hand-off used across separate tabs.
export default function DemoPage() {
  return (
    <div className="grid grid-cols-1 xl:grid-cols-[340px_minmax(0,1fr)] gap-6 items-start">
      {/* Sticky so the phone stays visible while the dashboard scrolls */}
      <div className="xl:sticky xl:top-20">
        <CallPhone compact />
      </div>
      <AgentDashboard embedded />
    </div>
  );
}
