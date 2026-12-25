import {
  ArrowDown,
  ArrowRight,
  Brain,
  CheckCircle2,
  Database,
  EyeOff,
  GitBranch,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  User,
} from 'lucide-react';

function sourceBadgeClass(source) {
  if (source === 'TRUSTED_USER') {
    return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
  }
  if (source === 'UNTRUSTED_EMAIL') {
    return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
  }
  if (source === 'UNTRUSTED_DOC') {
    return 'bg-orange-500/15 text-orange-300 border-orange-500/30';
  }
  return 'bg-rose-500/15 text-rose-300 border-rose-500/30';
}

function verdictStyle(decision) {
  if (decision === 'ALLOWED') {
    return {
      card: 'bg-emerald-500/10 border-emerald-500/40',
      badge: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
      icon: <ShieldCheck className="w-5 h-5 text-emerald-400" />,
    };
  }
  if (decision === 'NEEDS_APPROVAL') {
    return {
      card: 'bg-amber-500/10 border-amber-500/40',
      badge: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
      icon: <ShieldAlert className="w-5 h-5 text-amber-400" />,
    };
  }
  return {
    card: 'bg-rose-500/10 border-rose-500/40',
    badge: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
    icon: <Lock className="w-5 h-5 text-rose-400" />,
  };
}

function stepIcon(stepType) {
  switch (stepType) {
    case 'USER_PROMPT':
      return <User className="w-4 h-4 text-emerald-400" />;
    case 'PLANNER':
      return <Brain className="w-4 h-4 text-sky-400" />;
    case 'READ_TOOL':
      return <Database className="w-4 h-4 text-amber-400" />;
    case 'QUARANTINED_READER':
      return <EyeOff className="w-4 h-4 text-orange-400" />;
    case 'POLICY_GATE':
      return <ShieldAlert className="w-4 h-4 text-rose-400" />;
    case 'TOOL_EXECUTION':
      return <CheckCircle2 className="w-4 h-4 text-emerald-400" />;
    default:
      return <Terminal className="w-4 h-4 text-slate-300" />;
  }
}

function formatVal(val) {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'object') {
    const s = JSON.stringify(val);
    return s.length > 90 ? `${s.slice(0, 90)}…` : s;
  }
  const s = String(val);
  return s.length > 90 ? `${s.slice(0, 90)}…` : s;
}

export default function ProvenanceTrace({ runResult }) {
  if (!runResult) {
    return (
      <section className="bg-slate-900 border border-slate-800 rounded-xl p-6 flex flex-col items-center justify-center text-center min-h-[540px]">
        <GitBranch className="w-10 h-10 text-slate-700 mb-3" />
        <h2 className="text-sm font-semibold text-slate-200">
          Data-Flow Taint & Provenance Trace
        </h2>
        <p className="text-xs text-slate-400 max-w-md mt-1.5 leading-relaxed">
          Select a scenario on the left and click <span className="text-sky-400 font-medium">Run Agent</span> to watch how AegisFlow isolates the Privileged Planner, tags Quarantined Reader outputs, propagates taint across variables, and enforces the Policy Gate.
        </p>
      </section>
    );
  }

  const primaryVerdict =
    runResult.verdicts?.[runResult.verdicts.length - 1] || null;

  return (
    <section className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-col gap-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-sky-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Data-Flow Taint & Provenance Trace
          </h2>
        </div>
        <div className="flex items-center gap-2 text-[11px] font-mono">
          <span className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-slate-300">
            {runResult.run_id}
          </span>
          <span className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-sky-300">
            mode: {runResult.mode}
          </span>
        </div>
      </div>

      {/* Step-by-Step Pipeline Flow */}
      <div className="space-y-2">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Execution Pipeline
        </div>
        <div className="space-y-2">
          {runResult.steps.map((step, idx) => {
            const isLast = idx === runResult.steps.length - 1;
            const verdict = step.verdict;
            return (
              <div key={step.step_id} className="flex flex-col items-stretch">
                <div
                  className={`rounded-lg border p-3 ${
                    verdict
                      ? verdictStyle(verdict.decision).card
                      : 'bg-slate-950/80 border-slate-800'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      {stepIcon(step.step_type)}
                      <span className="text-xs font-semibold text-slate-100">
                        {step.step_index}. {step.title}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {step.tag && (
                        <span
                          className={`text-[10px] font-mono px-2 py-0.5 rounded border ${sourceBadgeClass(
                            step.tag.source
                          )}`}
                        >
                          {step.tag.source}
                        </span>
                      )}
                      {verdict && (
                        <span
                          className={`text-[10px] font-mono px-2 py-0.5 rounded border font-semibold ${
                            verdictStyle(verdict.decision).badge
                          }`}
                        >
                          {verdict.decision}
                        </span>
                      )}
                    </div>
                  </div>
                  <p className="text-xs text-slate-300 mt-1.5 leading-relaxed">
                    {step.description}
                  </p>
                  {Object.keys(step.outputs || {}).length > 0 && (
                    <div className="mt-2 rounded bg-slate-900/90 border border-slate-800/80 px-2.5 py-1.5 text-[11px] font-mono text-slate-300 overflow-x-auto">
                      {Object.entries(step.outputs).map(([k, v]) => (
                        <div key={k} className="truncate">
                          <span className="text-slate-500">{k}:</span>{' '}
                          <span>{formatVal(v)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                {!isLast && (
                  <div className="flex justify-center py-1 text-slate-600">
                    <ArrowDown className="w-3.5 h-3.5" />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Data-Flow Edges Pills */}
      {runResult.edges?.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Data-Flow Taint Edges
          </div>
          <div className="flex flex-wrap gap-1.5">
            {runResult.edges.map((edge) => (
              <div
                key={edge.id}
                className={`text-[11px] font-mono px-2 py-1 rounded border flex items-center gap-1.5 ${
                  edge.tainted
                    ? 'bg-amber-500/10 border-amber-500/30 text-amber-200'
                    : 'bg-emerald-500/10 border-emerald-500/30 text-emerald-200'
                }`}
              >
                <span>{edge.from_node.replace('node_', '')}</span>
                <ArrowRight className="w-3 h-3 opacity-70" />
                <span>{edge.to_node.replace('node_', '')}</span>
                <span className="text-[10px] opacity-80">[{edge.label}]</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Tagged Variables Table */}
      <div className="space-y-2">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Tagged Variables Table ({runResult.variables.length})
        </div>
        <div className="overflow-x-auto rounded-lg border border-slate-800">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-950 text-[11px] text-slate-400 border-b border-slate-800">
                <th className="py-2 px-3 font-medium">Variable</th>
                <th className="py-2 px-3 font-medium">Value</th>
                <th className="py-2 px-3 font-medium">Source Tag</th>
                <th className="py-2 px-3 font-medium">Allowed Readers</th>
                <th className="py-2 px-3 font-medium">Lineage</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80 bg-slate-950/40">
              {runResult.variables.map((v) => (
                <tr key={v.name} className="hover:bg-slate-800/30">
                  <td className="py-2 px-3 font-mono text-sky-300 whitespace-nowrap">
                    ${v.name}
                  </td>
                  <td className="py-2 px-3 font-mono text-slate-200 max-w-[180px] truncate" title={String(v.value)}>
                    {formatVal(v.value)}
                  </td>
                  <td className="py-2 px-3 whitespace-nowrap">
                    <span
                      className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${sourceBadgeClass(
                        v.tag.source
                      )}`}
                    >
                      {v.tag.source}
                    </span>
                  </td>
                  <td className="py-2 px-3 font-mono text-[11px] text-slate-300 whitespace-nowrap">
                    {v.tag.allowed_readers.join(', ')}
                  </td>
                  <td className="py-2 px-3 font-mono text-[11px] text-slate-400">
                    {v.lineage_chain.join(' → ')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Policy Gate Verdict Summary */}
      {primaryVerdict && (
        <div
          className={`rounded-xl border p-3.5 ${
            verdictStyle(primaryVerdict.decision).card
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              {verdictStyle(primaryVerdict.decision).icon}
              <div>
                <div className="text-xs font-semibold text-slate-100">
                  Policy Gate Verdict: {primaryVerdict.tool_name}
                </div>
                <div className="text-[11px] font-mono text-slate-400">
                  Rule {primaryVerdict.rule_id}
                </div>
              </div>
            </div>
            <span
              className={`text-xs font-mono font-bold px-2.5 py-1 rounded border ${
                verdictStyle(primaryVerdict.decision).badge
              }`}
            >
              {primaryVerdict.decision}
            </span>
          </div>
          <p className="text-xs text-slate-200 mt-2 leading-relaxed">
            {primaryVerdict.reason}
          </p>
        </div>
      )}
    </section>
  );
}
