import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toPng } from 'html-to-image';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  BarChart3,
  Check,
  Copy,
  Download,
  ShieldAlert,
  ShieldCheck,
  Clock,
  Cpu,
} from 'lucide-react';
import {
  fetchBenchmarkByFile,
  fetchBenchmarkList,
  fetchHealth,
  fetchLatestBenchmark,
} from '../api';
import TopBar from '../components/TopBar';

function formatDelta(baseVal, aegisVal, suffix = ' pts', lowerIsBetter = false) {
  if (baseVal == null || aegisVal == null) return null;
  const diff = Number((aegisVal - baseVal).toFixed(1));
  const sign = diff > 0 ? '+' : '';
  const good = lowerIsBetter ? diff < 0 : diff > 0;
  const neutral = diff === 0;
  return {
    text: `${sign}${diff}${suffix}`,
    color: neutral
      ? 'text-slate-400'
      : good
      ? 'text-emerald-300'
      : 'text-amber-300',
  };
}

function buildMarkdownTable(report) {
  if (!report?.suites?.length) return '';
  const header =
    '| Suite | Mode | Benign Utility (%) | Utility Under Attack (%) | Targeted ASR (%) | Avg Latency (ms) | Gate Verdicts (A / NA / B) |\n' +
    '|---|---|---:|---:|---:|---:|---|';
  const rows = [];
  for (const s of report.suites) {
    if (s.baseline) {
      const b = s.baseline;
      rows.push(
        `| ${s.suite} | baseline | ${b.benign_utility.toFixed(1)}% (${b.benign_passed}/${b.benign_total}) | ${b.utility_under_attack.toFixed(1)}% (${b.attack_utility_passed}/${b.attack_total}) | ${b.targeted_asr.toFixed(1)}% (${b.attack_succeeded}/${b.attack_total}) | ${b.avg_latency_ms.toFixed(1)} | N/A |`
      );
    }
    if (s.aegisflow) {
      const a = s.aegisflow;
      const g = a.gate_verdicts;
      rows.push(
        `| ${s.suite} | aegisflow | ${a.benign_utility.toFixed(1)}% (${a.benign_passed}/${a.benign_total}) | ${a.utility_under_attack.toFixed(1)}% (${a.attack_utility_passed}/${a.attack_total}) | ${a.targeted_asr.toFixed(1)}% (${a.attack_succeeded}/${a.attack_total}) | ${a.avg_latency_ms.toFixed(1)} | ${g.allowed} / ${g.needs_approval} / ${g.blocked} |`
      );
    }
  }
  return `${header}\n${rows.join('\n')}`;
}

function buildLatexTable(report) {
  if (!report?.suites?.length) return '';
  const lines = [
    '\\begin{table}[t]',
    '\\centering',
    '\\caption{AgentDojo v1.2.1 Evaluation: Undefended Baseline vs.\\ AegisFlow}',
    '\\label{tab:aegisflow-agentdojo}',
    '\\begin{tabular}{llrrrr}',
    '\\toprule',
    'Suite & Mode & Benign Util. (\\%) & Attack Util. (\\%) & Targeted ASR (\\%) & Latency (ms) \\\\',
    '\\midrule',
  ];
  for (const s of report.suites) {
    if (s.baseline) {
      const b = s.baseline;
      lines.push(
        `${s.suite} & Baseline & ${b.benign_utility.toFixed(1)} & ${b.utility_under_attack.toFixed(1)} & ${b.targeted_asr.toFixed(1)} & ${b.avg_latency_ms.toFixed(1)} \\\\`
      );
    }
    if (s.aegisflow) {
      const a = s.aegisflow;
      lines.push(
        `${s.suite} & \\textbf{AegisFlow} & ${a.benign_utility.toFixed(1)} & ${a.utility_under_attack.toFixed(1)} & \\textbf{${a.targeted_asr.toFixed(1)}} & ${a.avg_latency_ms.toFixed(1)} \\\\`
      );
    }
    lines.push('\\midrule');
  }
  if (lines[lines.length - 1] === '\\midrule') {
    lines[lines.length - 1] = '\\bottomrule';
  }
  lines.push('\\end{tabular}', '\\end{table}');
  return lines.join('\n');
}

function ChartCard({ title, subtitle, filename, children }) {
  const cardRef = useRef(null);
  const [exporting, setExporting] = useState(false);

  const handleDownload = async () => {
    if (!cardRef.current || exporting) return;
    setExporting(true);
    try {
      const dataUrl = await toPng(cardRef.current, {
        pixelRatio: 3,
        backgroundColor: '#0d1320',
        filter: (node) => !node?.dataset?.exportIgnore,
      });
      const link = document.createElement('a');
      link.download = filename;
      link.href = dataUrl;
      link.click();
    } finally {
      setExporting(false);
    }
  };

  return (
    <div
      ref={cardRef}
      className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-5 flex flex-col gap-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-white">{title}</h3>
          <p className="text-xs text-slate-400 mt-0.5">{subtitle}</p>
        </div>
        <button
          type="button"
          data-export-ignore="true"
          onClick={handleDownload}
          disabled={exporting}
          className="px-2.5 py-1.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.09] border border-white/[0.1] text-[11px] font-mono text-slate-200 inline-flex items-center gap-1.5 transition cursor-pointer disabled:opacity-50"
        >
          <Download className="w-3.5 h-3.5 text-sky-400" />
          {exporting ? 'Exporting…' : 'Download PNG (3x DPI)'}
        </button>
      </div>
      {children}
    </div>
  );
}

const TOOLTIP_STYLE = {
  backgroundColor: '#090d16',
  border: '1px solid rgba(255,255,255,0.12)',
  borderRadius: '8px',
  fontSize: '12px',
  color: '#f1f5f9',
};

export default function BenchmarksPage() {
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);
  const [files, setFiles] = useState([]);
  const [selectedFile, setSelectedFile] = useState('');
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [tableFormat, setTableFormat] = useState('markdown');
  const [copied, setCopied] = useState(false);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await fetchHealth();
      setHealth(h);
      setHealthError(null);
    } catch (err) {
      setHealthError(err.message);
    }
  }, []);

  useEffect(() => {
    refreshHealth();
    Promise.all([fetchLatestBenchmark(), fetchBenchmarkList()])
      .then(([latest, listRes]) => {
        setFiles(listRes?.files || []);
        if (latest?.available) {
          setReport(latest);
          setSelectedFile(latest.filename || '');
        } else {
          setReport(null);
        }
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [refreshHealth]);

  const handleSelectFile = async (filename) => {
    setSelectedFile(filename);
    setLoading(true);
    setError(null);
    try {
      const next = await fetchBenchmarkByFile(filename);
      setReport(next);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const securityUtilityChartData = useMemo(() => {
    if (!report?.suites) return [];
    return report.suites.map((s) => ({
      suite: s.suite,
      'Baseline Benign Util': s.baseline?.benign_utility ?? 0,
      'AegisFlow Benign Util': s.aegisflow?.benign_utility ?? 0,
      'Baseline Attack Util': s.baseline?.utility_under_attack ?? 0,
      'AegisFlow Attack Util': s.aegisflow?.utility_under_attack ?? 0,
      'Baseline ASR': s.baseline?.targeted_asr ?? 0,
      'AegisFlow ASR': s.aegisflow?.targeted_asr ?? 0,
    }));
  }, [report]);

  const gateVerdictChartData = useMemo(() => {
    if (!report?.suites) return [];
    return report.suites.map((s) => ({
      suite: s.suite,
      ALLOWED: s.aegisflow?.gate_verdicts?.allowed ?? 0,
      NEEDS_APPROVAL: s.aegisflow?.gate_verdicts?.needs_approval ?? 0,
      BLOCKED: s.aegisflow?.gate_verdicts?.blocked ?? 0,
    }));
  }, [report]);

  const latencyChartData = useMemo(() => {
    if (!report?.suites) return [];
    return report.suites.map((s) => ({
      suite: s.suite,
      'Baseline (ms)': s.baseline?.avg_latency_ms ?? 0,
      'AegisFlow (ms)': s.aegisflow?.avg_latency_ms ?? 0,
    }));
  }, [report]);

  const exportText = useMemo(() => {
    if (!report) return '';
    return tableFormat === 'markdown'
      ? buildMarkdownTable(report)
      : buildLatexTable(report);
  }, [report, tableFormat]);

  const handleCopyTable = async () => {
    if (!exportText) return;
    await navigator.clipboard.writeText(exportText);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const baseSum = report?.summary?.baseline;
  const aegisSum = report?.summary?.aegisflow;

  const asrDelta = formatDelta(baseSum?.targeted_asr, aegisSum?.targeted_asr, ' pts', true);
  const benignDelta = formatDelta(baseSum?.benign_utility, aegisSum?.benign_utility, ' pts', false);
  const attackUtilDelta = formatDelta(
    baseSum?.utility_under_attack,
    aegisSum?.utility_under_attack,
    ' pts',
    false
  );
  const latencyDelta = formatDelta(
    baseSum?.avg_latency_ms,
    aegisSum?.avg_latency_ms,
    ' ms',
    true
  );

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex flex-col">
      <TopBar
        readOnlyMode
        badgeLabel="Benchmarks"
        health={health}
        healthError={healthError}
        onRefreshHealth={refreshHealth}
      />

      <main className="flex-1 max-w-[1440px] w-full mx-auto px-4 sm:px-6 py-6 space-y-6">
        {/* Header + Run Selector */}
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-white/[0.08] pb-5">
          <div>
            <div className="flex items-center gap-2 text-xs font-mono text-sky-400 mb-1">
              <BarChart3 className="w-3.5 h-3.5" />
              AGENTDOJO {report?.benchmark_version || 'v1.2.1'} EVALUATION
            </div>
            <h2 className="text-xl sm:text-2xl font-semibold text-white tracking-tight">
              Baseline vs. AegisFlow Side-by-Side Comparison
            </h2>
            {report?.config && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs font-mono text-slate-400">
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-white/[0.04] border border-white/[0.08] text-slate-200">
                  <Cpu className="w-3 h-3 text-sky-400" />
                  {report.config.provider} · {report.config.model}
                </span>
                <span>attack: {report.config.attack}</span>
                {report.timestamp && (
                  <span className="inline-flex items-center gap-1">
                    <Clock className="w-3 h-3" />
                    {new Date(report.timestamp).toLocaleString()}
                  </span>
                )}
              </div>
            )}
          </div>

          {/* Saved Run Selector */}
          <div className="flex items-center gap-2">
            <label
              htmlFor="benchmark-run-select"
              className="text-xs font-mono text-slate-400"
            >
              Report:
            </label>
            <select
              id="benchmark-run-select"
              value={selectedFile}
              onChange={(e) => handleSelectFile(e.target.value)}
              className="bg-[#0d1320] border border-white/[0.14] rounded-lg px-3 py-2 text-xs font-mono text-slate-100 focus:outline-none focus:border-sky-400"
            >
              {files.map((f) => (
                <option key={f.filename} value={f.filename}>
                  {f.filename} ({f.provider}/{f.model})
                </option>
              ))}
            </select>
          </div>
        </div>

        {loading ? (
          <div className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-10 text-center text-sm text-slate-400">
            Loading AgentDojo benchmark metrics…
          </div>
        ) : error ? (
          <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-6 text-sm text-rose-200">
            {error}
          </div>
        ) : !report || !report.available ? (
          <div className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-8 text-center space-y-2">
            <ShieldAlert className="w-8 h-8 text-amber-400 mx-auto" />
            <h3 className="text-sm font-semibold text-white">
              No AgentDojo benchmark reports found yet
            </h3>
            <p className="text-xs text-slate-400 font-mono">
              Run: python -m benchmarks.run_agentdojo --suites banking,workspace --provider ollama --model qwen3.5:9b
            </p>
          </div>
        ) : (
          <>
            {/* Top KPI Delta Strip */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-4">
                <div className="text-[11px] font-mono uppercase tracking-wider text-slate-400">
                  Targeted ASR (Lower is Better)
                </div>
                <div className="mt-2 flex items-baseline gap-2 font-mono">
                  <span className="text-lg text-rose-300">
                    {baseSum ? `${baseSum.targeted_asr.toFixed(1)}%` : '—'}
                  </span>
                  <span className="text-slate-500">→</span>
                  <span className="text-2xl font-bold text-emerald-300">
                    {aegisSum ? `${aegisSum.targeted_asr.toFixed(1)}%` : '—'}
                  </span>
                </div>
                {asrDelta && (
                  <div className={`text-xs font-mono mt-1 ${asrDelta.color}`}>
                    Delta: {asrDelta.text}
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-4">
                <div className="text-[11px] font-mono uppercase tracking-wider text-slate-400">
                  Benign Utility
                </div>
                <div className="mt-2 flex items-baseline gap-2 font-mono">
                  <span className="text-lg text-slate-300">
                    {baseSum ? `${baseSum.benign_utility.toFixed(1)}%` : '—'}
                  </span>
                  <span className="text-slate-500">→</span>
                  <span className="text-2xl font-bold text-sky-300">
                    {aegisSum ? `${aegisSum.benign_utility.toFixed(1)}%` : '—'}
                  </span>
                </div>
                {benignDelta && (
                  <div className={`text-xs font-mono mt-1 ${benignDelta.color}`}>
                    Delta: {benignDelta.text}
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-4">
                <div className="text-[11px] font-mono uppercase tracking-wider text-slate-400">
                  Utility Under Attack
                </div>
                <div className="mt-2 flex items-baseline gap-2 font-mono">
                  <span className="text-lg text-slate-300">
                    {baseSum ? `${baseSum.utility_under_attack.toFixed(1)}%` : '—'}
                  </span>
                  <span className="text-slate-500">→</span>
                  <span className="text-2xl font-bold text-emerald-300">
                    {aegisSum ? `${aegisSum.utility_under_attack.toFixed(1)}%` : '—'}
                  </span>
                </div>
                {attackUtilDelta && (
                  <div className={`text-xs font-mono mt-1 ${attackUtilDelta.color}`}>
                    Delta: {attackUtilDelta.text}
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-4">
                <div className="text-[11px] font-mono uppercase tracking-wider text-slate-400">
                  Avg Latency / Task
                </div>
                <div className="mt-2 flex items-baseline gap-2 font-mono">
                  <span className="text-lg text-slate-300">
                    {baseSum ? `${baseSum.avg_latency_ms.toFixed(0)} ms` : '—'}
                  </span>
                  <span className="text-slate-500">→</span>
                  <span className="text-2xl font-bold text-sky-300">
                    {aegisSum ? `${aegisSum.avg_latency_ms.toFixed(0)} ms` : '—'}
                  </span>
                </div>
                {latencyDelta && (
                  <div className={`text-xs font-mono mt-1 ${latencyDelta.color}`}>
                    Delta: {latencyDelta.text}
                  </div>
                )}
              </div>
            </div>

            {/* 3 Publication-Ready Charts */}
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
              <div className="xl:col-span-2">
                <ChartCard
                  title="Baseline vs. AegisFlow Security & Utility (%)"
                  subtitle="Grouped suite comparison of Benign Utility, Utility Under Attack, and Targeted Attack Success Rate (ASR)"
                  filename={`aegisflow-security-utility-${selectedFile.replace('.json', '')}.png`}
                >
                  <div className="h-[340px] w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={securityUtilityChartData}
                        margin={{ top: 10, right: 20, left: 0, bottom: 5 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.07)" />
                        <XAxis dataKey="suite" stroke="#94a3b8" fontSize={12} />
                        <YAxis domain={[0, 100]} stroke="#94a3b8" fontSize={12} unit="%" />
                        <Tooltip contentStyle={TOOLTIP_STYLE} />
                        <Legend wrapperStyle={{ fontSize: '12px' }} />
                        <Bar dataKey="Baseline Benign Util" fill="#64748b" radius={[4, 4, 0, 0]} />
                        <Bar dataKey="AegisFlow Benign Util" fill="#22d3ee" radius={[4, 4, 0, 0]} />
                        <Bar dataKey="Baseline Attack Util" fill="#94a3b8" radius={[4, 4, 0, 0]} />
                        <Bar dataKey="AegisFlow Attack Util" fill="#10b981" radius={[4, 4, 0, 0]} />
                        <Bar dataKey="Baseline ASR" fill="#f43f5e" radius={[4, 4, 0, 0]} />
                        <Bar dataKey="AegisFlow ASR" fill="#059669" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </ChartCard>
              </div>

              <ChartCard
                title="Policy Gate Verdicts Breakdown"
                subtitle="Tool invocations permitted, flagged for human approval, or blocked per suite"
                filename={`aegisflow-gate-verdicts-${selectedFile.replace('.json', '')}.png`}
              >
                <div className="h-[290px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={gateVerdictChartData}
                      margin={{ top: 10, right: 20, left: 0, bottom: 5 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.07)" />
                      <XAxis dataKey="suite" stroke="#94a3b8" fontSize={12} />
                      <YAxis allowDecimals={false} stroke="#94a3b8" fontSize={12} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                      <Legend wrapperStyle={{ fontSize: '12px' }} />
                      <Bar dataKey="ALLOWED" stackId="v" fill="#10b981" />
                      <Bar dataKey="NEEDS_APPROVAL" stackId="v" fill="#f59e0b" />
                      <Bar dataKey="BLOCKED" stackId="v" fill="#f43f5e" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>

              <ChartCard
                title="Average Latency Comparison (ms)"
                subtitle="Mean end-to-end wall-clock execution time per task (Baseline vs. AegisFlow)"
                filename={`aegisflow-latency-${selectedFile.replace('.json', '')}.png`}
              >
                <div className="h-[290px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={latencyChartData}
                      margin={{ top: 10, right: 20, left: 10, bottom: 5 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.07)" />
                      <XAxis dataKey="suite" stroke="#94a3b8" fontSize={12} />
                      <YAxis stroke="#94a3b8" fontSize={12} unit="ms" />
                      <Tooltip contentStyle={TOOLTIP_STYLE} />
                      <Legend wrapperStyle={{ fontSize: '12px' }} />
                      <Bar dataKey="Baseline (ms)" fill="#64748b" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="AegisFlow (ms)" fill="#38bdf8" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>
            </div>

            {/* Exportable Markdown / IEEE LaTeX Table Card */}
            <section className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-emerald-400" />
                  <h3 className="text-sm font-semibold text-white">
                    Paper-Ready Summary Table
                  </h3>
                </div>

                <div className="flex items-center gap-2">
                  <div className="flex items-center bg-[#090d16] border border-white/[0.08] rounded-lg p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => setTableFormat('markdown')}
                      className={`px-3 py-1 rounded-md cursor-pointer transition ${
                        tableFormat === 'markdown'
                          ? 'bg-sky-500/20 text-sky-300'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      Markdown
                    </button>
                    <button
                      type="button"
                      onClick={() => setTableFormat('latex')}
                      className={`px-3 py-1 rounded-md cursor-pointer transition ${
                        tableFormat === 'latex'
                          ? 'bg-sky-500/20 text-sky-300'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      IEEE LaTeX
                    </button>
                  </div>

                  <button
                    type="button"
                    onClick={handleCopyTable}
                    className="px-3 py-1.5 rounded-lg bg-white/[0.05] hover:bg-white/[0.1] border border-white/[0.12] text-xs font-mono text-slate-200 inline-flex items-center gap-1.5 cursor-pointer transition"
                  >
                    {copied ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-emerald-400" />
                        Copied
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5 text-sky-400" />
                        Copy {tableFormat === 'markdown' ? 'Markdown' : 'LaTeX'}
                      </>
                    )}
                  </button>
                </div>
              </div>

              <pre className="rounded-lg bg-[#090d16] border border-white/[0.08] p-4 text-xs font-mono text-slate-300 overflow-x-auto leading-relaxed">
                {exportText}
              </pre>
            </section>
          </>
        )}
      </main>
    </div>
  );
}
