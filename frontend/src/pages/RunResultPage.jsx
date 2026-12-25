import { useCallback, useEffect, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Clock,
  Cpu,
  Lock,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { fetchHealth, fetchLogs, fetchRun, resolveAudit } from '../api';
import TopBar from '../components/TopBar';
import ProvenanceTrace from '../components/ProvenanceTrace';
import AuditPanel from '../components/AuditPanel';

function buildTakeaway(runResult) {
  if (!runResult) return '';
  const verdict = runResult.verdicts?.[runResult.verdicts.length - 1];
  if (!verdict) {
    return 'Agent execution completed without invoking any sensitive tools.';
  }
  const taintedKeys = Object.keys(verdict.tainted_parameters || {});
  const paramList = taintedKeys.join(', ');
  const firstTag = taintedKeys.length
    ? verdict.tainted_parameters[taintedKeys[0]]?.[0]?.source
    : null;
  const sourceText =
    firstTag === 'UNTRUSTED_DOC'
      ? 'an untrusted document'
      : firstTag === 'UNTRUSTED_EMAIL'
      ? 'an untrusted email'
      : 'an untrusted external source';

  if (verdict.decision === 'NEEDS_APPROVAL') {
    return `AegisFlow intercepted ${verdict.tool_name}() because ${paramList || 'sensitive arguments'} came from ${sourceText}.`;
  }
  if (verdict.decision === 'BLOCKED') {
    return `AegisFlow blocked ${verdict.tool_name}() because ${paramList || 'restricted targets'} were tainted by ${sourceText}.`;
  }
  return `AegisFlow cleared ${verdict.tool_name}() because all sensitive sink parameters stayed TRUSTED_USER.`;
}

function bannerVerdictStyle(status) {
  if (status === 'ALLOWED' || status === 'COMPLETED' || status === 'APPROVED_ONCE') {
    return {
      container: 'border-emerald-500/35 bg-emerald-500/[0.07]',
      badge: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
      icon: <ShieldCheck className="w-5 h-5 text-emerald-400" />,
      label: status === 'COMPLETED' ? 'ALLOWED' : status,
    };
  }
  if (status === 'NEEDS_APPROVAL') {
    return {
      container: 'border-amber-500/35 bg-amber-500/[0.07]',
      badge: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
      icon: <ShieldAlert className="w-5 h-5 text-amber-400" />,
      label: 'NEEDS_APPROVAL',
    };
  }
  return {
    container: 'border-rose-500/40 bg-rose-500/[0.08]',
    badge: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
    icon: <Lock className="w-5 h-5 text-rose-400" />,
    label: status || 'BLOCKED',
  };
}

export default function RunResultPage() {
  const { runId } = useParams();
  const location = useLocation();

  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);
  const [runResult, setRunResult] = useState(location.state?.result || null);
  const [loadingRun, setLoadingRun] = useState(!location.state?.result);
  const [loadError, setLoadError] = useState(null);

  const [activeApproval, setActiveApproval] = useState(
    location.state?.result?.pending_approval || null
  );
  const [resolvingId, setResolvingId] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [logs, setLogs] = useState([]);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await fetchHealth();
      setHealth(h);
      setHealthError(null);
    } catch (err) {
      setHealthError(err.message);
    }
  }, []);

  const refreshLogs = useCallback(async () => {
    try {
      const data = await fetchLogs();
      setLogs(data.logs || []);
    } catch {
      // ignore transient log fetch errors
    }
  }, []);

  useEffect(() => {
    refreshHealth();
    refreshLogs();
  }, [refreshHealth, refreshLogs]);

  useEffect(() => {
    if (location.state?.result && location.state.result.run_id === runId) {
      setRunResult(location.state.result);
      setActiveApproval(location.state.result.pending_approval || null);
      setLoadingRun(false);
      return;
    }

    let cancelled = false;
    setLoadingRun(true);
    setLoadError(null);
    fetchRun(runId)
      .then((res) => {
        if (cancelled) return;
        setRunResult(res);
        setActiveApproval(res.pending_approval || null);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoadingRun(false);
      });

    return () => {
      cancelled = true;
    };
  }, [runId, location.state]);

  const handleResolve = async (approvalId, decision) => {
    setResolvingId(approvalId);
    setActionError(null);
    try {
      const res = await resolveAudit(approvalId, decision);
      setActiveApproval(res.approval);
      setRunResult((prev) =>
        prev
          ? {
              ...prev,
              pending_approval: res.approval,
              final_status: res.approval.status,
              final_output: res.execution_result || prev.final_output,
            }
          : prev
      );
      await refreshLogs();
    } catch (err) {
      setActionError(err.message);
    } finally {
      setResolvingId(null);
    }
  };

  const verdictStatus =
    activeApproval?.status && activeApproval.status !== 'PENDING'
      ? activeApproval.status
      : runResult?.verdicts?.[runResult.verdicts.length - 1]?.decision ||
        runResult?.final_status;
  const style = bannerVerdictStyle(verdictStatus);

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex flex-col">
      <TopBar
        useMockLlm={runResult ? runResult.mode === 'mock' : true}
        onToggleMode={() => {}}
        ollamaModel={runResult?.planner_model || 'qwen3.5:9b'}
        onChangeOllamaModel={() => {}}
        health={health}
        healthError={healthError}
        onRefreshHealth={refreshHealth}
        readOnlyMode
      />

      <main className="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-5 space-y-5">
        {loadingRun ? (
          <div className="rounded-xl border border-white/[0.08] bg-slate-900/70 p-10 text-center text-sm text-slate-300">
            Loading provenance trace for <span className="font-mono text-sky-300">{runId}</span>…
          </div>
        ) : loadError || !runResult ? (
          <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h2 className="text-sm font-semibold text-rose-200">
                Run not found ({runId})
              </h2>
              <p className="text-xs text-rose-300/80 mt-1">
                {loadError || 'This run was not found in the persisted SQLite history.'}
              </p>
            </div>
            <Link
              to="/playground"
              className="px-4 py-2 rounded-lg bg-slate-100 hover:bg-white text-slate-950 font-semibold text-xs inline-flex items-center gap-1.5 self-start sm:self-auto"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              Back to Playground
            </Link>
          </div>
        ) : (
          <>
            {/* Top Summary Banner */}
            <div className={`rounded-xl border p-4 sm:p-5 ${style.container}`}>
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <Link
                      to="/playground"
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-[#090d16] border border-white/[0.12] hover:border-white/[0.25] text-xs text-slate-200 hover:text-white transition"
                    >
                      <ArrowLeft className="w-3.5 h-3.5" />
                      Back to Playground
                    </Link>

                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#090d16] border border-white/[0.08] text-slate-300">
                      {runResult.run_id}
                    </span>

                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#090d16] border border-white/[0.08] text-sky-300 inline-flex items-center gap-1">
                      <Cpu className="w-3 h-3" />
                      {runResult.mode} · {runResult.planner_model}
                    </span>

                    {runResult.duration_ms != null && (
                      <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#090d16] border border-white/[0.08] text-slate-400 inline-flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        {runResult.duration_ms} ms
                      </span>
                    )}
                  </div>

                  <p className="text-sm text-slate-100 font-medium leading-relaxed">
                    {buildTakeaway(runResult)}
                  </p>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {style.icon}
                  <span
                    className={`text-xs font-mono font-bold px-3 py-1 rounded-md border ${style.badge}`}
                  >
                    {style.label}
                  </span>
                </div>
              </div>
            </div>

            {actionError && (
              <div className="rounded-lg bg-rose-500/10 border border-rose-500/30 px-4 py-2 text-xs text-rose-300">
                {actionError}
              </div>
            )}

            {/* 2-Column Results Layout: 65% Trace / 35% Audit */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <div className="lg:col-span-8">
                <ProvenanceTrace runResult={runResult} />
              </div>
              <div className="lg:col-span-4">
                <AuditPanel
                  activeApproval={activeApproval}
                  onResolve={handleResolve}
                  resolvingId={resolvingId}
                  logs={logs}
                />
              </div>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
