import { motion } from 'framer-motion';
import {
  CheckCircle2,
  Cpu,
  EyeOff,
  Loader2,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Tag,
  User,
} from 'lucide-react';

const STAGE_META = {
  user: {
    title: 'User Prompt',
    subtitle: 'TRUSTED_USER',
    icon: User,
    tone: 'emerald',
  },
  planner: {
    title: 'Privileged Planner',
    subtitle: 'Plans tool calls',
    icon: Cpu,
    tone: 'sky',
  },
  reader: {
    title: 'Quarantined Reader',
    subtitle: 'Zero tool access',
    icon: EyeOff,
    tone: 'amber',
  },
  taint: {
    title: 'Taint Tagging',
    subtitle: 'UNTRUSTED_* lineage',
    icon: Tag,
    tone: 'orange',
  },
  gate: {
    title: 'Policy Gate',
    subtitle: 'Verifies sinks',
    icon: ShieldAlert,
    tone: 'rose',
  },
};

const ACTIVE_CARD_STYLES = {
  emerald: 'border-emerald-500/50 bg-emerald-500/[0.08] text-emerald-300',
  sky: 'border-sky-500/50 bg-sky-500/[0.08] text-sky-300',
  amber: 'border-amber-500/50 bg-amber-500/[0.08] text-amber-300',
  orange: 'border-orange-500/50 bg-orange-500/[0.08] text-orange-300',
  rose: 'border-rose-500/50 bg-rose-500/[0.08] text-rose-300',
};

function doneBadge(stage) {
  if (stage.id === 'gate' && stage.decision === 'BLOCKED') {
    return {
      card: 'border-rose-500/45 bg-rose-500/[0.08]',
      icon: <Lock className="w-4 h-4 text-rose-400" />,
      statusText: 'BLOCKED',
      statusClass: 'text-rose-300',
    };
  }
  if (stage.id === 'gate' && stage.decision === 'NEEDS_APPROVAL') {
    return {
      card: 'border-amber-500/45 bg-amber-500/[0.08]',
      icon: <ShieldAlert className="w-4 h-4 text-amber-400" />,
      statusText: 'INTERCEPTED',
      statusClass: 'text-amber-300',
    };
  }
  if (stage.id === 'gate' && stage.decision === 'ALLOWED') {
    return {
      card: 'border-emerald-500/45 bg-emerald-500/[0.08]',
      icon: <ShieldCheck className="w-4 h-4 text-emerald-400" />,
      statusText: 'ALLOWED',
      statusClass: 'text-emerald-300',
    };
  }
  return {
    card: 'border-emerald-500/35 bg-emerald-500/[0.05]',
    icon: <CheckCircle2 className="w-4 h-4 text-emerald-400" />,
    statusText: 'DONE',
    statusClass: 'text-emerald-300',
  };
}

export default function ExecutionLoader({ stages, caption, modeLabel, modelLabel }) {
  const completedCount = stages.filter((s) => s.status === 'done').length;

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="fixed inset-0 z-50 bg-[#090d16]/95 backdrop-blur-md flex items-center justify-center p-4 sm:p-8"
    >
      <div className="max-w-4xl w-full rounded-2xl border border-white/[0.1] bg-[#0d1320] p-6 sm:p-8 shadow-2xl">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-7">
          <div className="flex items-center gap-2 text-xs font-mono text-slate-300">
            <span className="h-2 w-2 rounded-full bg-sky-400 animate-pulse" />
            EXECUTING DUAL-LLM + POLICY PIPELINE
          </div>
          <div className="text-xs font-mono text-slate-400">
            {modeLabel}
            {modelLabel ? ` · ${modelLabel}` : ''}
          </div>
        </div>

        {/* 5-Stage Pipeline Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-5 gap-3">
            {stages.map((stage, idx) => {
              const meta = STAGE_META[stage.id];
              const Icon = meta.icon;
              const isActive = stage.status === 'active';
              const isDone = stage.status === 'done';
              const doneStyle = isDone ? doneBadge(stage) : null;

              return (
                <motion.div
                  key={stage.id}
                  animate={{
                    y: isActive ? -3 : 0,
                  }}
                  transition={{ duration: 0.2 }}
                  className={`rounded-xl border p-3.5 bg-[#090d16] transition-colors flex flex-col justify-between min-h-[112px] ${
                    isDone
                      ? doneStyle.card
                      : isActive
                      ? ACTIVE_CARD_STYLES[meta.tone]
                      : 'border-white/[0.07] text-slate-500'
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between mb-2">
                      {isDone ? (
                        doneStyle.icon
                      ) : isActive ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <Icon className="w-4 h-4 opacity-50" />
                      )}
                      <span
                        className={`text-[10px] font-mono ${
                          isDone
                            ? doneStyle.statusClass
                            : isActive
                            ? 'text-sky-300'
                            : 'text-slate-600'
                        }`}
                      >
                        {isDone
                          ? doneStyle.statusText
                          : isActive
                          ? 'RUNNING'
                          : `0${idx + 1}`}
                      </span>
                    </div>
                    <div
                      className={`text-xs font-semibold ${
                        isDone || isActive ? 'text-slate-100' : 'text-slate-400'
                      }`}
                    >
                      {meta.title}
                    </div>
                    <div className="text-[11px] font-mono opacity-80 mt-0.5">
                      {meta.subtitle}
                    </div>
                  </div>

                  <div className="mt-2 pt-2 border-t border-white/[0.06] text-[10px] font-mono truncate opacity-85">
                    {stage.detail || 'Queued'}
                  </div>
                </motion.div>
              );
            })}
        </div>

        {/* 1-Line Plain-English Status Caption */}
        <div className="mt-7 pt-5 border-t border-white/[0.08] flex items-center justify-between gap-4">
          <p className="text-xs sm:text-sm text-slate-200 font-medium">
            {caption}
          </p>
          <span className="text-[11px] font-mono text-slate-400 shrink-0">
            {completedCount}/{stages.length} stages complete
          </span>
        </div>
      </div>
    </motion.div>
  );
}
