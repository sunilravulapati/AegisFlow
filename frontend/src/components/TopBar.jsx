import { Link, useLocation } from 'react-router-dom';
import { ShieldCheck, Cpu, Activity, RefreshCw, ArrowLeft, BarChart3, FlaskConical, Database } from 'lucide-react';

export default function TopBar({
  useMockLlm,
  onToggleMode,
  ollamaModel,
  onChangeOllamaModel,
  health,
  healthError,
  onRefreshHealth,
  readOnlyMode = false,
  badgeLabel = 'Playground',
}) {
  const location = useLocation();
  const backendOnline = health?.status === 'ok' && !healthError;
  const ollamaReady = Boolean(health?.ollama_reachable);
  const availableModels = health?.available_models?.length
    ? health.available_models
    : [health?.planner_model || 'qwen3.5:9b'];

  const isBenchmarks = location.pathname.startsWith('/benchmarks');
  const isPlayground = location.pathname.startsWith('/playground');
  const isRegistry = location.pathname.startsWith('/registry');

  return (
    <header className="border-b border-white/[0.08] bg-[#090d16]/90 backdrop-blur sticky top-0 z-20">
      <div className="max-w-[1600px] mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-100 border border-white/[0.08] bg-white/[0.03] hover:bg-white/[0.07] px-2.5 py-1.5 rounded-lg transition"
            title="Back to Home"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Home</span>
          </Link>

          <Link to="/" className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
              <ShieldCheck className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-sm font-semibold tracking-tight text-slate-100">
                  AegisFlow
                </h1>
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                  {badgeLabel}
                </span>
              </div>
              <p className="text-[11px] text-slate-400 hidden xl:block">
                Provenance-Aware Parameter Guardrails Against Indirect Prompt Injection
              </p>
            </div>
          </Link>

          {/* Route Navigation Pills */}
          <nav className="hidden sm:flex items-center gap-1 ml-2 pl-3 border-l border-white/[0.08] text-xs">
            <Link
              to="/playground"
              className={`px-2.5 py-1.5 rounded-md inline-flex items-center gap-1.5 transition ${
                isPlayground
                  ? 'bg-white/[0.08] text-white font-medium'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-white/[0.04]'
              }`}
            >
              <FlaskConical className="w-3.5 h-3.5" />
              Playground
            </Link>
            <Link
              to="/registry"
              className={`px-2.5 py-1.5 rounded-md inline-flex items-center gap-1.5 transition ${
                isRegistry
                  ? 'bg-white/[0.08] text-white font-medium'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-white/[0.04]'
              }`}
            >
              <Database className="w-3.5 h-3.5" />
              Registry
            </Link>
            <Link
              to="/benchmarks"
              className={`px-2.5 py-1.5 rounded-md inline-flex items-center gap-1.5 transition ${
                isBenchmarks
                  ? 'bg-white/[0.08] text-white font-medium'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-white/[0.04]'
              }`}
            >
              <BarChart3 className="w-3.5 h-3.5" />
              Benchmarks
            </Link>
          </nav>
        </div>

        <div className="flex items-center gap-3 flex-wrap">
          {!readOnlyMode && (
            <>
              {/* Mock vs Ollama Toggle */}
              <div className="flex items-center bg-slate-950 border border-slate-800 rounded-lg p-1 text-xs">
                <button
                  type="button"
                  onClick={() => onToggleMode(true)}
                  className={`px-3 py-1.5 rounded-md font-medium transition cursor-pointer ${
                    useMockLlm
                      ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                      : 'text-slate-400 hover:text-slate-200 border border-transparent'
                  }`}
                >
                  Mock Mode
                </button>
                <button
                  type="button"
                  onClick={() => onToggleMode(false)}
                  className={`px-3 py-1.5 rounded-md font-medium transition flex items-center gap-1.5 cursor-pointer ${
                    !useMockLlm
                      ? 'bg-sky-500/20 text-sky-300 border border-sky-500/30'
                      : 'text-slate-400 hover:text-slate-200 border border-transparent'
                  }`}
                >
                  <Cpu className="w-3.5 h-3.5" />
                  Ollama Local LLM
                  <span
                    title={ollamaReady ? 'Ollama reachable' : 'Ollama offline'}
                    className={`h-2 w-2 rounded-full ${
                      ollamaReady ? 'bg-emerald-400' : 'bg-amber-400'
                    }`}
                  />
                </button>
              </div>

              {!useMockLlm && (
                <select
                  value={ollamaModel}
                  onChange={(e) => onChangeOllamaModel(e.target.value)}
                  aria-label="Select Ollama model"
                  className="bg-slate-950 border border-sky-500/40 rounded-lg px-2.5 py-1.5 text-xs font-mono text-sky-200 focus:outline-none focus:border-sky-400"
                >
                  {availableModels.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              )}
            </>
          )}

          {/* Health Status Badge */}
          <button
            type="button"
            onClick={onRefreshHealth}
            title="Refresh backend health"
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-medium cursor-pointer transition ${
              backendOnline
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/15'
                : 'bg-rose-500/10 border-rose-500/30 text-rose-300 hover:bg-rose-500/15'
            }`}
          >
            <Activity className="w-3.5 h-3.5" />
            <span>{backendOnline ? 'Backend Online' : 'Backend Offline'}</span>
            <RefreshCw className="w-3 h-3 opacity-70" />
          </button>
        </div>
      </div>
    </header>
  );
}
