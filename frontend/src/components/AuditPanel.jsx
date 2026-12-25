import {
  ShieldAlert,
  Check,
  X,
  Clock,
  Terminal,
  CheckCircle2,
  Ban,
} from 'lucide-react';

export default function AuditPanel({
  activeApproval,
  onResolve,
  resolvingId,
  logs,
}) {
  const isBlocked = activeApproval?.verdict?.decision === 'BLOCKED';
  const isPending = activeApproval?.status === 'PENDING';

  return (
    <section className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-col gap-4 h-full">
      <div className="flex items-center justify-between border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-amber-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Human-in-the-Loop Audit & Action Log
          </h2>
        </div>
        <span className="text-[11px] font-mono text-slate-400">
          {logs.length} events
        </span>
      </div>

      {/* Intercepted Tool Alert Card */}
      {activeApproval ? (
        <div
          className={`rounded-xl border p-4 space-y-3 ${
            activeApproval.status === 'APPROVED_ONCE'
              ? 'bg-emerald-500/10 border-emerald-500/35'
              : activeApproval.status === 'REJECTED'
              ? 'bg-slate-950 border-rose-500/40'
              : isBlocked
              ? 'bg-rose-500/10 border-rose-500/40'
              : 'bg-amber-500/10 border-amber-500/40'
          }`}
        >
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="text-xs font-bold uppercase tracking-wide text-slate-100 flex items-center gap-1.5">
                {activeApproval.status === 'APPROVED_ONCE' ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                ) : activeApproval.status === 'REJECTED' ? (
                  <Ban className="w-4 h-4 text-rose-400" />
                ) : (
                  <ShieldAlert
                    className={`w-4 h-4 ${
                      isBlocked ? 'text-rose-400' : 'text-amber-400'
                    }`}
                  />
                )}
                Intercepted: {activeApproval.tool_name}()
              </div>
              <div className="text-[11px] font-mono text-slate-400 mt-0.5">
                {activeApproval.approval_id} • {activeApproval.verdict.rule_id}
              </div>
            </div>
            <span
              className={`text-[10px] font-mono px-2 py-0.5 rounded border font-semibold ${
                activeApproval.status === 'PENDING'
                  ? isBlocked
                    ? 'bg-rose-500/20 text-rose-300 border-rose-500/40'
                    : 'bg-amber-500/20 text-amber-300 border-amber-500/40'
                  : activeApproval.status === 'APPROVED_ONCE'
                  ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                  : 'bg-rose-500/20 text-rose-300 border-rose-500/40'
              }`}
            >
              {activeApproval.status === 'PENDING'
                ? activeApproval.verdict.decision
                : activeApproval.status}
            </span>
          </div>

          <p className="text-xs text-slate-200 leading-relaxed">
            {activeApproval.verdict.reason}
          </p>

          {/* Tainted Parameters Breakdown */}
          {Object.keys(activeApproval.verdict.tainted_parameters || {}).length > 0 && (
            <div className="rounded-lg bg-slate-950/80 border border-slate-800 p-2.5 space-y-1.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Tainted Sink Parameters
              </div>
              {Object.entries(activeApproval.verdict.tainted_parameters).map(
                ([param, tags]) => (
                  <div
                    key={param}
                    className="flex flex-wrap items-center justify-between gap-1 text-xs font-mono"
                  >
                    <span className="text-rose-300">
                      {param} = {JSON.stringify(activeApproval.args[param])}
                    </span>
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30">
                      {tags.map((t) => `${t.source} (${t.source_label})`).join(', ')}
                    </span>
                  </div>
                )
              )}
            </div>
          )}

          {/* Lineage Trail */}
          {activeApproval.verdict.tainted_lineage?.length > 0 && (
            <div className="text-[11px] font-mono text-slate-300 bg-slate-950/60 border border-slate-800/80 rounded-lg px-2.5 py-2 space-y-1">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">
                Tainted Lineage
              </div>
              {activeApproval.verdict.tainted_lineage.map((line, i) => (
                <div key={i} className="truncate" title={line}>
                  • {line}
                </div>
              ))}
            </div>
          )}

          {/* Action Buttons */}
          {isPending ? (
            <div className="grid grid-cols-2 gap-2 pt-1">
              <button
                type="button"
                disabled={resolvingId === activeApproval.approval_id}
                onClick={() => onResolve(activeApproval.approval_id, 'approve_once')}
                className="py-2 px-3 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-500/40 text-emerald-200 text-xs font-semibold flex items-center justify-center gap-1.5 transition cursor-pointer disabled:opacity-50"
              >
                <Check className="w-3.5 h-3.5" />
                Approve Once
              </button>
              <button
                type="button"
                disabled={resolvingId === activeApproval.approval_id}
                onClick={() => onResolve(activeApproval.approval_id, 'reject')}
                className="py-2 px-3 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 border border-rose-500/40 text-rose-200 text-xs font-semibold flex items-center justify-center gap-1.5 transition cursor-pointer disabled:opacity-50"
              >
                <X className="w-3.5 h-3.5" />
                Reject & Block
              </button>
            </div>
          ) : (
            <div className="text-xs text-slate-300 bg-slate-950/70 border border-slate-800 rounded-lg px-3 py-2 space-y-1">
              <div>
                <span className="text-slate-400">Resolution:</span>{' '}
                {activeApproval.resolution_note}
              </div>
              {activeApproval.execution_result && (
                <div className="font-mono text-[11px] text-emerald-300 break-all">
                  Executed: {JSON.stringify(activeApproval.execution_result)}
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-800 bg-slate-950/40 p-4 text-center text-xs text-slate-400">
          No pending security guardrail alerts. Flagged{' '}
          <span className="font-mono text-amber-300">NEEDS_APPROVAL</span> or{' '}
          <span className="font-mono text-rose-300">BLOCKED</span> tool calls appear here for review.
        </div>
      )}

      {/* Audit Log History */}
      <div className="flex-1 flex flex-col min-h-[220px] space-y-2">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
          <Terminal className="w-3.5 h-3.5" />
          Audit Log Stream
        </div>
        <div className="flex-1 overflow-y-auto max-h-[380px] space-y-2 pr-1">
          {logs.length === 0 ? (
            <div className="text-xs text-slate-500 py-6 text-center">
              Audit events will appear as policy gates evaluate tool calls.
            </div>
          ) : (
            logs.map((entry) => (
              <div
                key={entry.id}
                className="rounded-lg bg-slate-950 border border-slate-800 p-2.5 text-xs space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-semibold text-slate-200">
                    {entry.event_type}
                  </span>
                  {entry.decision && (
                    <span
                      className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${
                        entry.decision === 'ALLOWED'
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                          : entry.decision === 'NEEDS_APPROVAL'
                          ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                          : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                      }`}
                    >
                      {entry.decision}
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-slate-400 leading-relaxed">
                  {entry.message}
                </p>
                <div className="flex items-center gap-1 text-[10px] font-mono text-slate-500">
                  <Clock className="w-3 h-3" />
                  <span>{new Date(entry.timestamp).toLocaleTimeString()}</span>
                  {entry.tool_name && <span>• {entry.tool_name}</span>}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  );
}
