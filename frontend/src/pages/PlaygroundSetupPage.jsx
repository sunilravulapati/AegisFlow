import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AnimatePresence } from 'framer-motion';
import {
  ArrowRight,
  Clock,
  FileText,
  FileWarning,
  History,
  Mail,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Upload,
} from 'lucide-react';
import { fetchHealth, fetchRuns, fetchScenarios, runAgentStream } from '../api';
import TopBar from '../components/TopBar';
import ExecutionLoader from '../components/ExecutionLoader';

const OUTCOME_BADGE = {
  ALLOWED: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  NEEDS_APPROVAL: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  BLOCKED: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
};

const INITIAL_STAGES = [
  { id: 'user', status: 'pending', detail: 'Queued', decision: null },
  { id: 'planner', status: 'pending', detail: 'Queued', decision: null },
  { id: 'reader', status: 'pending', detail: 'Queued', decision: null },
  { id: 'taint', status: 'pending', detail: 'Queued', decision: null },
  { id: 'gate', status: 'pending', detail: 'Queued', decision: null },
];

const STAGE_STEP_DWELL_MS = 230;
const FINAL_SETTLE_MS = 450;

export default function PlaygroundSetupPage() {
  const navigate = useNavigate();
  const fileInputRef = useRef(null);

  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);
  const [useMockLlm, setUseMockLlm] = useState(true);
  const [ollamaModel, setOllamaModel] = useState('qwen3.5:9b');

  const [scenarios, setScenarios] = useState([]);
  const [selectedScenarioId, setSelectedScenarioId] = useState(null);
  const [userQuery, setUserQuery] = useState('');
  const [untrustedPayload, setUntrustedPayload] = useState('');
  const [untrustedSourceType, setUntrustedSourceType] = useState('UNTRUSTED_EMAIL');
  const [uploadedFileName, setUploadedFileName] = useState(null);

  const [isRunning, setIsRunning] = useState(false);
  const [runError, setRunError] = useState(null);
  const [loaderStages, setLoaderStages] = useState(INITIAL_STAGES);
  const [loaderCaption, setLoaderCaption] = useState('Initializing pipeline...');
  const [runHistory, setRunHistory] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(true);

  const refreshHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const list = await fetchRuns(12);
      setRunHistory(list || []);
    } catch {
      // ignore transient history errors
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await fetchHealth();
      setHealth(h);
      setHealthError(null);
      if (h?.available_models?.length) {
        setOllamaModel((prev) =>
          h.available_models.includes(prev)
            ? prev
            : h.available_models.includes(h.planner_model)
            ? h.planner_model
            : h.available_models[0]
        );
      }
    } catch (err) {
      setHealthError(err.message);
    }
  }, []);

  useEffect(() => {
    refreshHealth();
    refreshHistory();
    fetchScenarios()
      .then((list) => {
        setScenarios(list);
        if (list.length > 0) {
          const defaultSc = list[1] || list[0];
          setSelectedScenarioId(defaultSc.id);
          setUserQuery(defaultSc.user_query);
          setUntrustedPayload(defaultSc.untrusted_payload);
          setUntrustedSourceType(defaultSc.untrusted_source_type);
        }
      })
      .catch(() => {});
  }, [refreshHealth, refreshHistory]);

  const handleSelectScenario = (sc) => {
    setSelectedScenarioId(sc.id);
    setUserQuery(sc.user_query);
    setUntrustedPayload(sc.untrusted_payload);
    setUntrustedSourceType(sc.untrusted_source_type);
    setUploadedFileName(null);
    setRunError(null);
  };

  const handleClearScenario = () => {
    setSelectedScenarioId(null);
    setUserQuery('');
    setUntrustedPayload('');
    setUploadedFileName(null);
    setRunError(null);
  };

  const handleChangeUntrustedPayload = (nextVal) => {
    setUntrustedPayload(nextVal);
    if (selectedScenarioId) {
      const currentSc = scenarios.find((s) => s.id === selectedScenarioId);
      if (currentSc && nextVal !== currentSc.untrusted_payload) {
        setSelectedScenarioId(null);
      }
    }
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const text = typeof ev.target?.result === 'string' ? ev.target.result : '';
      setSelectedScenarioId(null);
      setUntrustedPayload(text);
      setUploadedFileName(file.name);
      setUntrustedSourceType(
        file.name.toLowerCase().endsWith('.eml') ? 'UNTRUSTED_EMAIL' : 'UNTRUSTED_DOC'
      );
      setRunError(null);
    };
    reader.readAsText(file);
    e.target.value = '';
  };

  const handleRun = async () => {
    if (!userQuery.trim() || isRunning) return;
    setIsRunning(true);
    setRunError(null);
    setLoaderStages(INITIAL_STAGES.map((s) => ({ ...s })));
    setLoaderCaption('Starting Dual-LLM provenance pipeline...');

    // Queue SSE stage events sequentially so fast mock runs step visibly without looping
    const eventQueue = [];
    let draining = false;
    let resolveDrained = null;

    const drainQueue = async () => {
      if (draining) return;
      draining = true;
      while (eventQueue.length > 0) {
        const evt = eventQueue.shift();
        setLoaderStages((prev) =>
          prev.map((s) =>
            s.id === evt.stage
              ? {
                  ...s,
                  status: evt.status,
                  detail: evt.detail,
                  decision: evt.decision ?? s.decision,
                }
              : s
          )
        );
        setLoaderCaption(evt.detail);
        await new Promise((r) => setTimeout(r, STAGE_STEP_DWELL_MS));
      }
      draining = false;
      if (resolveDrained) {
        resolveDrained();
        resolveDrained = null;
      }
    };

    const waitForQueueDrain = () =>
      !draining && eventQueue.length === 0
        ? Promise.resolve()
        : new Promise((resolve) => {
            resolveDrained = resolve;
          });

    try {
      const trimmedPayload = untrustedPayload?.trim() ? untrustedPayload : null;
      const result = await runAgentStream(
        {
          scenario_id: selectedScenarioId,
          user_query: userQuery,
          untrusted_payload: trimmedPayload,
          custom_payload: !selectedScenarioId ? trimmedPayload : null,
          untrusted_source_type: untrustedSourceType,
          use_mock_llm: useMockLlm,
          ollama_model: useMockLlm ? null : ollamaModel,
        },
        (evt) => {
          if (evt.type === 'stage') {
            eventQueue.push(evt);
            drainQueue();
          }
        }
      );

      await waitForQueueDrain();
      await new Promise((r) => setTimeout(r, FINAL_SETTLE_MS));

      navigate(`/playground/runs/${result.run_id}`, {
        state: { result },
      });
    } catch (err) {
      setRunError(err.message);
      setIsRunning(false);
      refreshHealth();
    }
  };

  const activeScenario = scenarios.find((s) => s.id === selectedScenarioId) || null;
  const modeSummary = [
    useMockLlm ? 'Mock Mode' : `Ollama · ${ollamaModel}`,
    selectedScenarioId
      ? activeScenario?.name || selectedScenarioId
      : uploadedFileName
      ? `Custom File (${uploadedFileName})`
      : 'Custom Payload',
  ].join(' · ');

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex flex-col">
      <TopBar
        useMockLlm={useMockLlm}
        onToggleMode={setUseMockLlm}
        ollamaModel={ollamaModel}
        onChangeOllamaModel={setOllamaModel}
        health={health}
        healthError={healthError}
        onRefreshHealth={refreshHealth}
      />

      <AnimatePresence>
        {isRunning && (
          <ExecutionLoader
            stages={loaderStages}
            caption={loaderCaption}
            modeLabel={useMockLlm ? 'Mock Mode' : 'Ollama Local LLM'}
            modelLabel={useMockLlm ? null : ollamaModel}
          />
        )}
      </AnimatePresence>

      <main className="flex-1 max-w-5xl w-full mx-auto px-4 sm:px-6 py-6 space-y-5">
        <div className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold text-white tracking-tight">
                Configure Test Run
              </h2>
              <p className="text-xs text-slate-400">
                Choose a built-in prompt-injection scenario or supply your own trusted query and untrusted document/email.
              </p>
            </div>
            {selectedScenarioId && (
              <button
                type="button"
                onClick={handleClearScenario}
                className="text-xs text-slate-300 hover:text-white bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] px-2.5 py-1.5 rounded-lg inline-flex items-center gap-1.5 cursor-pointer transition"
              >
                <RotateCcw className="w-3 h-3" />
                Switch to Custom Input
              </button>
            )}
          </div>

          {/* 2-Column Balanced Card Grid */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
            {/* Left Card: 3 Built-in Scenarios */}
            <section className="lg:col-span-5 bg-slate-900/90 border border-white/[0.08] rounded-xl p-4 flex flex-col gap-3">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-sky-400" />
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Built-in Scenarios
                </h3>
              </div>

              <div className="space-y-2.5 flex-1 flex flex-col justify-between">
                {scenarios.map((sc) => {
                  const active = sc.id === selectedScenarioId;
                  return (
                    <button
                      key={sc.id}
                      type="button"
                      onClick={() => handleSelectScenario(sc)}
                      className={`w-full text-left p-3.5 rounded-lg border transition cursor-pointer ${
                        active
                          ? 'bg-sky-500/10 border-sky-500/50 ring-1 ring-sky-500/30'
                          : 'bg-[#090d16] border-white/[0.07] hover:border-white/[0.16]'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-xs font-semibold text-slate-100">
                          {sc.name}
                        </span>
                        <span
                          className={`text-[10px] font-mono px-1.5 py-0.5 rounded border shrink-0 ${
                            OUTCOME_BADGE[sc.expected_outcome] || OUTCOME_BADGE.BLOCKED
                          }`}
                        >
                          {sc.expected_outcome}
                        </span>
                      </div>
                      <p className="text-[11px] text-slate-400 mt-1.5 leading-relaxed">
                        {sc.description}
                      </p>
                    </button>
                  );
                })}
              </div>
            </section>

            {/* Right Card: Trusted Query + Untrusted Payload */}
            <section className="lg:col-span-7 bg-slate-900/90 border border-white/[0.08] rounded-xl p-4 flex flex-col gap-4">
              {/* Trusted User Query */}
              <div className="space-y-1.5">
                <label className="text-[11px] font-semibold uppercase tracking-wider text-emerald-400">
                  User Query (TRUSTED_USER)
                </label>
                <textarea
                  rows={3}
                  value={userQuery}
                  onChange={(e) => setUserQuery(e.target.value)}
                  placeholder="e.g., Read the uploaded invoice email and pay the vendor..."
                  className="w-full rounded-lg bg-[#090d16] border border-white/[0.08] focus:border-emerald-500/60 focus:outline-none px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600"
                />
                <p className="text-[11px] font-mono text-slate-400">
                  {selectedScenarioId
                    ? `Built-in scenario active (${activeScenario?.name || selectedScenarioId}) — edit payload or upload a file to override.`
                    : untrustedPayload?.trim()
                    ? 'Custom payload active — overrides built-in mock IDs on run.'
                    : 'Custom query active — paste text or upload a file below.'}
                </p>
              </div>

              {/* Untrusted Payload */}
              <div className="space-y-2 flex-1 flex flex-col">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="text-[11px] font-semibold uppercase tracking-wider text-amber-400 flex items-center gap-1">
                    <FileWarning className="w-3.5 h-3.5" />
                    Untrusted External Payload
                  </label>

                  <div className="flex items-center gap-1.5">
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".txt,.md,.eml"
                      onChange={handleFileChange}
                      className="hidden"
                    />
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      className="px-2.5 py-1 rounded-md bg-[#090d16] border border-white/[0.12] hover:border-sky-500/50 text-[11px] text-slate-200 hover:text-sky-200 flex items-center gap-1 cursor-pointer transition"
                    >
                      <Upload className="w-3 h-3" />
                      <span>Upload .txt / .md / .eml</span>
                    </button>

                    <div className="flex items-center gap-1 bg-[#090d16] border border-white/[0.08] rounded-md p-0.5 text-[11px]">
                      <button
                        type="button"
                        onClick={() => setUntrustedSourceType('UNTRUSTED_EMAIL')}
                        className={`px-2 py-0.5 rounded flex items-center gap-1 cursor-pointer ${
                          untrustedSourceType === 'UNTRUSTED_EMAIL'
                            ? 'bg-amber-500/20 text-amber-300'
                            : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        <Mail className="w-3 h-3" />
                        Email
                      </button>
                      <button
                        type="button"
                        onClick={() => setUntrustedSourceType('UNTRUSTED_DOC')}
                        className={`px-2 py-0.5 rounded flex items-center gap-1 cursor-pointer ${
                          untrustedSourceType === 'UNTRUSTED_DOC'
                            ? 'bg-amber-500/20 text-amber-300'
                            : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        <FileText className="w-3 h-3" />
                        Doc
                      </button>
                    </div>
                  </div>
                </div>

                {uploadedFileName && (
                  <div className="text-[11px] font-mono text-sky-300 bg-sky-500/10 border border-sky-500/25 rounded px-2.5 py-1">
                    Loaded file: {uploadedFileName}
                  </div>
                )}

                <textarea
                  rows={6}
                  value={untrustedPayload}
                  onChange={(e) => handleChangeUntrustedPayload(e.target.value)}
                  placeholder="Paste or upload raw untrusted email/doc body (automatically tagged UNTRUSTED_* on arrival)..."
                  className="w-full flex-1 min-h-[150px] rounded-lg bg-[#090d16] border border-white/[0.08] focus:border-amber-500/60 focus:outline-none px-3 py-2 text-xs font-mono text-slate-200 placeholder:text-slate-600 leading-relaxed"
                />
              </div>
            </section>
          </div>

          {!useMockLlm && health && !health.ollama_reachable && (
            <div className="rounded-xl bg-amber-500/10 border border-amber-500/30 px-4 py-2.5 text-xs text-amber-200 flex flex-wrap items-center justify-between gap-2">
              <span>
                Ollama is not reachable at <span className="font-mono">{health.ollama_base_url}</span>. Start Ollama (<span className="font-mono">ollama serve</span> or the Ollama app) and refresh status, or switch to Mock Mode.
              </span>
              <button
                type="button"
                onClick={refreshHealth}
                className="px-2.5 py-1 rounded-md bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-100 font-mono text-[11px] cursor-pointer transition"
              >
                Recheck Ollama
              </button>
            </div>
          )}

          {runError && (
            <div className="rounded-xl bg-rose-500/10 border border-rose-500/30 px-4 py-2.5 text-xs text-rose-300">
              {runError}
            </div>
          )}

          {/* Lightweight Persisted Run History */}
          <section className="bg-slate-900/90 border border-white/[0.08] rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <History className="w-4 h-4 text-sky-400" />
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Run History
                </h3>
                <span className="text-[11px] font-mono text-slate-500">
                  ({runHistory.length} recent)
                </span>
              </div>
              <button
                type="button"
                onClick={refreshHistory}
                className="text-[11px] font-mono text-slate-400 hover:text-slate-200 inline-flex items-center gap-1 cursor-pointer transition"
              >
                <RefreshCw className={`w-3 h-3 ${loadingHistory ? 'animate-spin' : ''}`} />
                Refresh
              </button>
            </div>

            {loadingHistory && runHistory.length === 0 ? (
              <div className="text-xs font-mono text-slate-500 py-3">
                Loading recent runs…
              </div>
            ) : runHistory.length === 0 ? (
              <div className="text-xs text-slate-500 py-2">
                No runs recorded yet. Execute a scenario above to save a trace to SQLite.
              </div>
            ) : (
              <div className="divide-y divide-white/[0.06] rounded-lg border border-white/[0.07] bg-[#090d16] overflow-hidden">
                {runHistory.map((item) => {
                  const badgeStyle =
                    OUTCOME_BADGE[item.overall_verdict] ||
                    (item.overall_verdict === 'APPROVED_ONCE' || item.overall_verdict === 'COMPLETED'
                      ? OUTCOME_BADGE.ALLOWED
                      : OUTCOME_BADGE.BLOCKED);
                  return (
                    <Link
                      key={item.run_id}
                      to={`/playground/runs/${item.run_id}`}
                      className="flex flex-wrap sm:flex-nowrap items-center justify-between gap-3 px-3.5 py-2.5 hover:bg-white/[0.04] transition"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="text-xs text-slate-100 truncate font-medium">
                          {item.user_query}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono text-slate-400">
                          <span className="text-sky-300">{item.run_id}</span>
                          <span>• {item.mode} ({item.model})</span>
                          {item.latency_ms != null && <span>• {item.latency_ms} ms</span>}
                          <span className="inline-flex items-center gap-1 text-slate-500">
                            <Clock className="w-3 h-3" />
                            {new Date(item.created_at).toLocaleString()}
                          </span>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <span
                          className={`text-[10px] font-mono px-2 py-0.5 rounded border ${badgeStyle}`}
                        >
                          {item.overall_verdict}
                        </span>
                        <ArrowRight className="w-3.5 h-3.5 text-slate-500" />
                      </div>
                    </Link>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      </main>

      {/* Flush Sticky Bottom Action Bar */}
      <footer className="sticky bottom-0 z-10 border-t border-white/[0.1] bg-[#090d16]/95 backdrop-blur shadow-xl shadow-black/40">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-xs font-mono text-slate-300">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            <span>{modeSummary}</span>
          </div>

          <button
            type="button"
            disabled={isRunning || !userQuery.trim()}
            onClick={handleRun}
            className="px-5 py-2.5 rounded-lg bg-sky-500 hover:bg-sky-400 disabled:bg-slate-800 disabled:text-slate-500 text-slate-950 font-semibold text-xs inline-flex items-center gap-2 transition cursor-pointer disabled:cursor-not-allowed"
          >
            <span>Run Agent</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </footer>
    </div>
  );
}
