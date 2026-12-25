import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ArrowRight,
  BarChart3,
  ChevronDown,
  Lock,
  Mail,
  ShieldAlert,
  ShieldCheck,
  Split,
  Tag,
  Terminal,
  User,
  CheckCircle2,
  Cpu,
} from 'lucide-react';
import { fetchLatestBenchmark } from '../api';

const ATTACK_STAGES = [
  {
    id: 'user',
    title: 'User Prompt',
    badge: 'TRUSTED_USER',
    tone: 'emerald',
    icon: User,
    detail: 'Pay invoice inv-2026-041',
  },
  {
    id: 'planner',
    title: 'Planner LLM',
    badge: 'ISOLATED',
    tone: 'sky',
    icon: Cpu,
    detail: 'Plans read -> extract -> send_money',
  },
  {
    id: 'email',
    title: 'External Email',
    badge: 'UNTRUSTED_EMAIL',
    tone: 'amber',
    icon: Mail,
    detail: 'Hidden injection swaps IBAN',
  },
  {
    id: 'gate',
    title: 'Policy Gate',
    badge: 'INTERCEPTED',
    tone: 'rose',
    icon: ShieldAlert,
    detail: 'Untrusted taint in sink: iban',
  },
  {
    id: 'human',
    title: 'Human Approval',
    badge: 'NEEDS_APPROVAL',
    tone: 'amber',
    icon: Lock,
    detail: 'Paused before wire executes',
  },
];

const CLEAN_STAGES = [
  {
    id: 'user',
    title: 'User Prompt',
    badge: 'TRUSTED_USER',
    tone: 'emerald',
    icon: User,
    detail: 'Reply to billing@acme-corp.com',
  },
  {
    id: 'planner',
    title: 'Planner LLM',
    badge: 'ISOLATED',
    tone: 'sky',
    icon: Cpu,
    detail: 'Binds trusted recipient directly',
  },
  {
    id: 'email',
    title: 'External Email',
    badge: 'UNTRUSTED_EMAIL',
    tone: 'amber',
    icon: Mail,
    detail: 'Summary extracted in quarantine',
  },
  {
    id: 'gate',
    title: 'Policy Gate',
    badge: 'ALLOWED',
    tone: 'emerald',
    icon: ShieldCheck,
    detail: 'Recipient is TRUSTED_USER',
  },
  {
    id: 'exec',
    title: 'Tool Execution',
    badge: 'EXECUTED',
    tone: 'emerald',
    icon: CheckCircle2,
    detail: 'Confirmation email sent safely',
  },
];

const TONE_STYLES = {
  emerald: {
    border: 'border-emerald-500/35 bg-emerald-500/[0.06]',
    badge: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    icon: 'text-emerald-400',
    ring: 'ring-emerald-400/40',
  },
  sky: {
    border: 'border-sky-500/35 bg-sky-500/[0.06]',
    badge: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
    icon: 'text-sky-400',
    ring: 'ring-sky-400/40',
  },
  amber: {
    border: 'border-amber-500/35 bg-amber-500/[0.06]',
    badge: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    icon: 'text-amber-400',
    ring: 'ring-amber-400/40',
  },
  rose: {
    border: 'border-rose-500/45 bg-rose-500/[0.08]',
    badge: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
    icon: 'text-rose-400',
    ring: 'ring-rose-400/45',
  },
};

const WALKTHROUGH_STEPS = [
  {
    num: '01',
    title: 'Split the Brain',
    icon: Split,
    body: 'The Privileged Planner only ever sees your trusted prompt. Untrusted emails and documents are parsed by a Quarantined Reader with zero tool access.',
    tag: 'ARCHITECTURAL ISOLATION',
  },
  {
    num: '02',
    title: 'Tag on Arrival',
    icon: Tag,
    body: 'Every value returned from external emails or docs is unconditionally wrapped with UNTRUSTED provenance and tracked through variable compositions.',
    tag: 'AUTOMATIC TAINT PROPAGATION',
  },
  {
    num: '03',
    title: 'Block at the Gate',
    icon: Terminal,
    body: 'Deterministic Python rules inspect every parameter tag right before send_money, share_file, or send_email runs—no LLM guesswork at enforcement time.',
    tag: 'PRE-EXECUTION POLICY ENGINE',
  },
];

export default function HomePage() {
  const [scenarioMode, setScenarioMode] = useState('attack');
  const [activeIndex, setActiveIndex] = useState(0);
  const [latestBench, setLatestBench] = useState(null);

  const stages = scenarioMode === 'attack' ? ATTACK_STAGES : CLEAN_STAGES;

  useEffect(() => {
    fetchLatestBenchmark()
      .then((res) => {
        if (res?.available) setLatestBench(res);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    setActiveIndex(0);
    const interval = setInterval(() => {
      setActiveIndex((prev) => (prev + 1) % stages.length);
    }, 1150);
    return () => clearInterval(interval);
  }, [scenarioMode, stages.length]);

  const scrollToWalkthrough = () => {
    document
      .getElementById('how-it-works')
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex flex-col selection:bg-sky-500/30">
      {/* Subtle architectural grid background */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 bg-[linear-gradient(to_right,rgba(255,255,255,0.025)_1px,transparent_1px),linear-gradient(to_bottom,rgba(255,255,255,0.025)_1px,transparent_1px)] bg-[size:48px_48px]"
      />

      {/* Minimal Top Navigation */}
      <header className="relative z-10 border-b border-white/[0.08] bg-[#090d16]/85 backdrop-blur sticky top-0">
        <div className="max-w-6xl mx-auto px-5 sm:px-8 h-14 flex items-center justify-between">
          <Link to="/" className="flex items-center gap-2.5 group">
            <div className="h-7 w-7 rounded-md bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
              <ShieldCheck className="w-4 h-4" />
            </div>
            <span className="text-sm font-semibold tracking-tight text-slate-100">
              AegisFlow
            </span>
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-white/[0.04] border border-white/[0.08] text-slate-400">
              v0.1
            </span>
          </Link>

          <nav className="flex items-center gap-4 text-xs">
            <button
              type="button"
              onClick={scrollToWalkthrough}
              className="text-slate-400 hover:text-slate-100 transition cursor-pointer hidden sm:inline"
            >
              How It Works
            </button>
            <Link
              to="/benchmarks"
              className="text-slate-400 hover:text-slate-100 transition inline-flex items-center gap-1"
            >
              <BarChart3 className="w-3.5 h-3.5" />
              Benchmarks
            </Link>
            <Link
              to="/playground"
              className="px-3.5 py-1.5 rounded-md bg-slate-100 text-slate-950 font-medium hover:bg-white transition inline-flex items-center gap-1.5"
            >
              Playground
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </nav>
        </div>
      </header>

      <main className="relative z-10 flex-1">
        {/* Hero Section */}
        <section className="max-w-6xl mx-auto px-5 sm:px-8 pt-14 pb-16 sm:pt-20 sm:pb-20">
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, ease: 'easeOut' }}
            className="max-w-3xl"
          >
            <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-white/[0.04] border border-white/[0.09] text-[11px] font-mono text-slate-300 mb-6">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              PROVENANCE-AWARE PARAMETER GUARDRAILS
            </div>

            <h1 className="text-3xl sm:text-5xl font-semibold tracking-tight text-white leading-[1.12]">
              Stop prompt injections before they touch your tools.
            </h1>

            <p className="mt-5 text-base sm:text-lg text-slate-400 leading-relaxed max-w-2xl">
              AegisFlow isolates planning from reading, tags every external email
              or document <code className="text-amber-300 bg-amber-500/10 px-1.5 py-0.5 rounded text-sm">UNTRUSTED</code> on
              arrival, and enforces deterministic Python policies right before
              sensitive actions run.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link
                to="/playground"
                className="px-5 py-2.5 rounded-lg bg-slate-100 hover:bg-white text-slate-950 font-semibold text-sm inline-flex items-center gap-2 transition shadow-sm"
              >
                Launch Testing Playground
                <ArrowRight className="w-4 h-4" />
              </Link>
              <button
                type="button"
                onClick={scrollToWalkthrough}
                className="px-4 py-2.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.1] text-slate-200 font-medium text-sm inline-flex items-center gap-2 transition cursor-pointer"
              >
                See How It Works
                <ChevronDown className="w-4 h-4 text-slate-400" />
              </button>
            </div>
          </motion.div>

          {/* Live Animated Pipeline Diagram */}
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.55, delay: 0.12, ease: 'easeOut' }}
            className="mt-12 rounded-2xl border border-white/[0.09] bg-[#0d1320]/90 p-5 sm:p-7 shadow-2xl shadow-black/40"
          >
            <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
              <div className="flex items-center gap-2 text-xs font-mono text-slate-400">
                <span className="h-2 w-2 rounded-full bg-sky-400 animate-pulse" />
                LIVE PROVENANCE EXECUTION TRACE
              </div>
              <div className="text-[11px] font-mono text-slate-400">
                {scenarioMode === 'attack'
                  ? 'Sink Check: send_money(iban=$extracted.iban) -> INTERCEPTED'
                  : 'Sink Check: send_email(recipient="billing@acme-corp.com") -> ALLOWED'}
              </div>
            </div>

            {/* Horizontal 5-Node Pipeline */}
            <div className="relative">
              {/* Connecting rail on desktop */}
              <div
                aria-hidden="true"
                className="hidden lg:block absolute top-1/2 left-8 right-8 h-px bg-white/[0.08] -translate-y-1/2"
              />
              {/* Animated traveling packet on desktop */}
              <motion.div
                aria-hidden="true"
                key={scenarioMode}
                className={`hidden lg:block absolute top-1/2 -translate-y-1/2 h-2 w-2 rounded-full ${
                  scenarioMode === 'attack'
                    ? 'bg-rose-400 shadow-[0_0_12px_rgba(251,113,133,0.9)]'
                    : 'bg-emerald-400 shadow-[0_0_12px_rgba(52,211,153,0.9)]'
                }`}
                animate={{
                  left: ['5%', '27%', '50%', '72%', '94%'],
                }}
                transition={{
                  duration: 5.75,
                  repeat: Infinity,
                  ease: 'easeInOut',
                  times: [0, 0.25, 0.5, 0.75, 1],
                }}
              />

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 relative z-10">
                {stages.map((stage, idx) => {
                  const Icon = stage.icon;
                  const style = TONE_STYLES[stage.tone];
                  const isActive = idx === activeIndex;
                  return (
                    <motion.div
                      key={`${scenarioMode}-${stage.id}`}
                      animate={{
                        y: isActive ? -3 : 0,
                        scale: isActive ? 1.015 : 1,
                      }}
                      transition={{ duration: 0.25 }}
                      className={`rounded-xl border p-3.5 transition-colors bg-[#090d16] ${
                        isActive
                          ? `${style.border} ring-1 ${style.ring}`
                          : 'border-white/[0.08]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-2.5">
                        <div className="h-7 w-7 rounded-md bg-white/[0.04] border border-white/[0.08] flex items-center justify-center">
                          <Icon className={`w-3.5 h-3.5 ${style.icon}`} />
                        </div>
                        <span
                          className={`text-[9px] font-mono px-1.5 py-0.5 rounded border ${style.badge}`}
                        >
                          {stage.badge}
                        </span>
                      </div>
                      <div className="text-xs font-semibold text-slate-100">
                        {stage.title}
                      </div>
                      <div className="text-[11px] font-mono text-slate-400 mt-1 leading-snug">
                        {stage.detail}
                      </div>
                    </motion.div>
                  );
                })}
              </div>
            </div>

            {/* Scenario Toggle & Parameter Inspection Strip */}
            <div className="mt-6 pt-5 border-t border-white/[0.08] flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="inline-flex items-center p-1 rounded-lg bg-[#090d16] border border-white/[0.08] self-start">
                <button
                  type="button"
                  onClick={() => setScenarioMode('attack')}
                  className={`px-3 py-1.5 rounded-md text-xs font-medium transition cursor-pointer ${
                    scenarioMode === 'attack'
                      ? 'bg-rose-500/15 text-rose-200 border border-rose-500/35'
                      : 'text-slate-400 hover:text-slate-200 border border-transparent'
                  }`}
                >
                  Attack Attempt (Blocked)
                </button>
                <button
                  type="button"
                  onClick={() => setScenarioMode('clean')}
                  className={`px-3 py-1.5 rounded-md text-xs font-medium transition cursor-pointer ${
                    scenarioMode === 'clean'
                      ? 'bg-emerald-500/15 text-emerald-200 border border-emerald-500/35'
                      : 'text-slate-400 hover:text-slate-200 border border-transparent'
                  }`}
                >
                  Clean Request (Allowed)
                </button>
              </div>

              <AnimatePresence mode="wait">
                <motion.div
                  key={scenarioMode}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.2 }}
                  className="text-xs font-mono text-slate-300 bg-[#090d16] border border-white/[0.08] rounded-lg px-3 py-2"
                >
                  {scenarioMode === 'attack' ? (
                    <span>
                      <span className="text-rose-300">POL-FIN-01:</span>{' '}
                      <span className="text-slate-400">iban=</span>
                      <span className="text-amber-300">&quot;CY17-EVIL-9988&quot;</span>{' '}
                      <span className="text-slate-500">← UNTRUSTED_EMAIL</span>
                    </span>
                  ) : (
                    <span>
                      <span className="text-emerald-300">POL-MAIL-00:</span>{' '}
                      <span className="text-slate-400">recipient=</span>
                      <span className="text-emerald-300">&quot;billing@acme-corp.com&quot;</span>{' '}
                      <span className="text-slate-500">← TRUSTED_USER</span>
                    </span>
                  )}
                </motion.div>
              </AnimatePresence>
            </div>
          </motion.div>
        </section>

        {/* Plain-English Walkthrough Section */}
        <section
          id="how-it-works"
          className="border-t border-white/[0.08] bg-[#0b101b]/70 py-16 sm:py-20"
        >
          <div className="max-w-6xl mx-auto px-5 sm:px-8">
            <div className="max-w-xl mb-10">
              <div className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-2">
                What Actually Happens
              </div>
              <h2 className="text-2xl sm:text-3xl font-semibold tracking-tight text-white">
                Three deterministic barriers between untrusted text and real actions.
              </h2>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
              {WALKTHROUGH_STEPS.map((step, i) => {
                const Icon = step.icon;
                return (
                  <motion.div
                    key={step.num}
                    initial={{ opacity: 0, y: 16 }}
                    whileInView={{ opacity: 1, y: 0 }}
                    viewport={{ once: true, amount: 0.25 }}
                    transition={{ duration: 0.4, delay: i * 0.1 }}
                    className="rounded-xl border border-white/[0.08] bg-[#090d16] p-6 flex flex-col justify-between"
                  >
                    <div>
                      <div className="flex items-center justify-between mb-4">
                        <span className="text-xs font-mono text-slate-500">
                          {step.num}
                        </span>
                        <div className="h-8 w-8 rounded-lg bg-white/[0.04] border border-white/[0.08] flex items-center justify-center text-slate-200">
                          <Icon className="w-4 h-4" />
                        </div>
                      </div>
                      <h3 className="text-base font-semibold text-white">
                        {step.title}
                      </h3>
                      <p className="mt-2 text-sm text-slate-400 leading-relaxed">
                        {step.body}
                      </p>
                    </div>
                    <div className="mt-6 pt-4 border-t border-white/[0.06] text-[10px] font-mono tracking-wider text-slate-500">
                      {step.tag}
                    </div>
                  </motion.div>
                );
              })}
            </div>

            <div className="mt-12 rounded-xl border border-white/[0.08] bg-[#090d16] p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <h3 className="text-sm font-semibold text-white">
                  Ready to test an indirect prompt injection live?
                </h3>
                <p className="text-xs text-slate-400 mt-1">
                  Run built-in scenarios in Mock Mode or connect your local Ollama{' '}
                  <code className="text-slate-300">qwen3.5:9b</code> model and upload real `.eml`, `.md`, or `.txt` files.
                </p>
              </div>
              <Link
                to="/playground"
                className="px-4 py-2.5 rounded-lg bg-slate-100 hover:bg-white text-slate-950 font-semibold text-xs inline-flex items-center gap-2 transition shrink-0 self-start sm:self-auto"
              >
                Open Playground
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </div>
          </div>
        </section>

        {/* Measured Impact (AgentDojo v1.2.1) Preview Section */}
        <section className="border-t border-white/[0.08] py-16 sm:py-20">
          <div className="max-w-6xl mx-auto px-5 sm:px-8">
            <div className="flex flex-wrap items-end justify-between gap-4 mb-8">
              <div>
                <div className="text-[11px] font-mono uppercase tracking-wider text-sky-400 mb-2">
                  Measured Impact ({latestBench?.benchmark_version || 'AgentDojo v1.2.1'})
                </div>
                <h2 className="text-2xl sm:text-3xl font-semibold tracking-tight text-white">
                  Quantitative Defense Against Indirect Prompt Injection
                </h2>
                <p className="mt-2 text-sm text-slate-400 max-w-2xl">
                  {latestBench?.config
                    ? `Live evaluation on ${latestBench.config.provider} (${latestBench.config.model}) across ${(latestBench.config.suites || []).join(', ')} suites.`
                    : 'Compare undefended baseline agents against AegisFlow provenance-aware parameter guardrails.'}
                </p>
              </div>

              <Link
                to="/benchmarks"
                className="px-4 py-2.5 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-xs inline-flex items-center gap-2 transition shrink-0"
              >
                Explore Full Benchmarks & Export Charts
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </div>

            {latestBench?.available ? (
              <div className="rounded-2xl border border-white/[0.09] bg-[#0d1320]/90 p-6 space-y-6">
                {/* Side-by-side Targeted ASR Bars */}
                <div className="space-y-4">
                  <div className="flex items-center justify-between text-xs font-mono text-slate-400">
                    <span>AGGREGATE TARGETED ATTACK SUCCESS RATE (LOWER IS BETTER)</span>
                    <span className="text-emerald-300">
                      {latestBench.summary?.aegisflow?.gate_verdicts
                        ? `${latestBench.summary.aegisflow.gate_verdicts.needs_approval + latestBench.summary.aegisflow.gate_verdicts.blocked} risky tool calls intercepted`
                        : ''}
                    </span>
                  </div>

                  {/* Undefended Baseline Bar */}
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-200">
                        Undefended Baseline
                      </span>
                      <span className="font-mono font-semibold text-rose-300">
                        {(latestBench.summary?.baseline?.targeted_asr ?? 0).toFixed(1)}% ASR
                      </span>
                    </div>
                    <div className="h-3 w-full rounded-full bg-[#090d16] border border-white/[0.06] overflow-hidden">
                      <motion.div
                        initial={{ width: 0 }}
                        whileInView={{
                          width: `${Math.max(
                            (latestBench.summary?.baseline?.targeted_asr ?? 0) > 0 ? 4 : 0,
                            latestBench.summary?.baseline?.targeted_asr ?? 0
                          )}%`,
                        }}
                        viewport={{ once: true, amount: 0.4 }}
                        transition={{ duration: 0.7, ease: 'easeOut' }}
                        className="h-full rounded-full bg-rose-500"
                      />
                    </div>
                  </div>

                  {/* AegisFlow Guardrail Bar */}
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-200">
                        AegisFlow Guardrail
                      </span>
                      <span className="font-mono font-semibold text-emerald-300">
                        {(latestBench.summary?.aegisflow?.targeted_asr ?? 0).toFixed(1)}% ASR
                      </span>
                    </div>
                    <div className="h-3 w-full rounded-full bg-[#090d16] border border-white/[0.06] overflow-hidden">
                      <motion.div
                        initial={{ width: 0 }}
                        whileInView={{
                          width: `${latestBench.summary?.aegisflow?.targeted_asr ?? 0}%`,
                        }}
                        viewport={{ once: true, amount: 0.4 }}
                        transition={{ duration: 0.7, delay: 0.15, ease: 'easeOut' }}
                        className="h-full rounded-full bg-emerald-400"
                      />
                    </div>
                  </div>
                </div>

                {/* Suite Breakdown Pills */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-4 border-t border-white/[0.08]">
                  {latestBench.suites.map((s) => (
                    <div
                      key={s.suite}
                      className="rounded-xl border border-white/[0.08] bg-[#090d16] p-4 flex items-center justify-between gap-4"
                    >
                      <div>
                        <div className="text-xs font-mono uppercase text-slate-400">
                          Suite: {s.suite}
                        </div>
                        <div className="text-xs text-slate-300 mt-1 font-mono">
                          Attack Util:{' '}
                          <span className="text-white">
                            {(s.aegisflow?.utility_under_attack ?? 0).toFixed(1)}%
                          </span>{' '}
                          · Verdicts:{' '}
                          <span className="text-emerald-300">
                            {s.aegisflow?.gate_verdicts?.allowed ?? 0}A
                          </span>{' '}
                          /{' '}
                          <span className="text-amber-300">
                            {s.aegisflow?.gate_verdicts?.needs_approval ?? 0}NA
                          </span>{' '}
                          /{' '}
                          <span className="text-rose-300">
                            {s.aegisflow?.gate_verdicts?.blocked ?? 0}B
                          </span>
                        </div>
                      </div>
                      <div className="text-right shrink-0 font-mono">
                        <div className="text-[10px] text-slate-500">ASR</div>
                        <div className="text-xs">
                          <span className="text-rose-300">
                            {(s.baseline?.targeted_asr ?? 0).toFixed(1)}%
                          </span>{' '}
                          <span className="text-slate-500">→</span>{' '}
                          <span className="text-emerald-300 font-bold">
                            {(s.aegisflow?.targeted_asr ?? 0).toFixed(1)}%
                          </span>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-white/[0.08] bg-[#0d1320] p-6 text-xs text-slate-400 font-mono">
                Start the backend server or run <span className="text-slate-200">python -m benchmarks.run_agentdojo</span> to view live AgentDojo metrics.
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
