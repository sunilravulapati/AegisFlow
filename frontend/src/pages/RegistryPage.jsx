import { useCallback, useEffect, useState } from 'react';
import {
  Building2,
  Database,
  FileCheck2,
  MailCheck,
  Plus,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import {
  createRegistryItem,
  deleteRegistryItem,
  fetchHealth,
  fetchRegistry,
  updateRegistryItem,
} from '../api';
import TopBar from '../components/TopBar';

const ENTITY_META = {
  vendor_iban: {
    label: 'Vendor IBAN',
    icon: Building2,
    badge: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
    placeholder: 'DE89-NORTHSTAR-0042',
    hint: 'Auto-allows send_money when IBAN matches and amount <= max_amount (POL-REG-01).',
  },
  email_recipient: {
    label: 'Email Recipient',
    icon: MailCheck,
    badge: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    placeholder: 'internal-team@company.local',
    hint: 'Auto-allows untrusted-referenced recipients in send_email / share_file (POL-REG-02).',
  },
  safe_file: {
    label: 'Safe File',
    icon: FileCheck2,
    badge: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
    placeholder: 'public_index.md',
    hint: 'Catalogs known-safe workspace artifacts for policy auditing.',
  },
};

export default function RegistryPage() {
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);

  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busyId, setBusyId] = useState(null);

  // Add Trusted Entry form state
  const [entityType, setEntityType] = useState('vendor_iban');
  const [label, setLabel] = useState('');
  const [identifier, setIdentifier] = useState('');
  const [maxAmount, setMaxAmount] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState(null);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await fetchHealth();
      setHealth(h);
      setHealthError(null);
    } catch (err) {
      setHealthError(err.message);
    }
  }, []);

  const loadRegistry = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchRegistry();
      setItems(data || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshHealth();
    loadRegistry();
  }, [refreshHealth, loadRegistry]);

  const handleAddEntry = async (e) => {
    e.preventDefault();
    if (!label.trim() || !identifier.trim() || submitting) return;
    setSubmitting(true);
    setFormError(null);
    try {
      const parsedCap =
        entityType === 'vendor_iban' && maxAmount.trim() !== ''
          ? Number(maxAmount)
          : null;
      if (parsedCap !== null && (Number.isNaN(parsedCap) || parsedCap < 0)) {
        throw new Error('Max amount must be a non-negative number.');
      }

      const created = await createRegistryItem({
        entity_type: entityType,
        label: label.trim(),
        identifier: identifier.trim(),
        max_amount: parsedCap,
        active: true,
      });
      setItems((prev) => [created, ...prev]);
      setLabel('');
      setIdentifier('');
      setMaxAmount('');
    } catch (err) {
      setFormError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggleActive = async (item) => {
    setBusyId(item.id);
    setError(null);
    try {
      const updated = await updateRegistryItem(item.id, { active: !item.active });
      setItems((prev) => prev.map((row) => (row.id === item.id ? updated : row)));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (itemId) => {
    setBusyId(itemId);
    setError(null);
    try {
      await deleteRegistryItem(itemId);
      setItems((prev) => prev.filter((row) => row.id !== itemId));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyId(null);
    }
  };

  const activeMeta = ENTITY_META[entityType] || ENTITY_META.vendor_iban;
  const activeCount = items.filter((i) => i.active).length;

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex flex-col">
      <TopBar
        readOnlyMode
        badgeLabel="Trusted Registry"
        health={health}
        healthError={healthError}
        onRefreshHealth={refreshHealth}
      />

      <main className="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 py-6 space-y-6">
        {/* Page Header */}
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-white/[0.08] pb-5">
          <div>
            <div className="flex items-center gap-2 text-xs font-mono text-emerald-400 mb-1">
              <Database className="w-3.5 h-3.5" />
              POLICYENGINE TRUSTED SOURCE REGISTRY
            </div>
            <h2 className="text-xl sm:text-2xl font-semibold text-white tracking-tight">
              Trusted Vendors, Recipients & Safe Files
            </h2>
            <p className="text-xs text-slate-400 mt-1 max-w-2xl">
              Verified identifiers persisted in SQLite. PolicyEngine checks active records before blocking or escalating tainted sink arguments.
            </p>
          </div>

          <div className="flex items-center gap-2 text-xs font-mono">
            <span className="px-2.5 py-1 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 inline-flex items-center gap-1.5">
              <ShieldCheck className="w-3.5 h-3.5" />
              {activeCount} active / {items.length} total
            </span>
          </div>
        </div>

        {/* Add Trusted Entry Form */}
        <section className="rounded-xl border border-white/[0.08] bg-slate-900/90 p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Plus className="w-4 h-4 text-sky-400" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                Add Trusted Entry
              </h3>
            </div>
            <span className="text-[11px] font-mono text-slate-400 hidden sm:inline">
              {activeMeta.hint}
            </span>
          </div>

          <form onSubmit={handleAddEntry} className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-end">
            <div className="sm:col-span-3 space-y-1">
              <label className="text-[11px] font-mono text-slate-400 block">
                Entity Type
              </label>
              <select
                value={entityType}
                onChange={(e) => setEntityType(e.target.value)}
                className="w-full rounded-lg bg-[#090d16] border border-white/[0.1] focus:border-sky-500/60 focus:outline-none px-3 py-2 text-xs text-slate-100"
              >
                <option value="vendor_iban">vendor_iban</option>
                <option value="email_recipient">email_recipient</option>
                <option value="safe_file">safe_file</option>
              </select>
            </div>

            <div className="sm:col-span-3 space-y-1">
              <label className="text-[11px] font-mono text-slate-400 block">
                Display Label
              </label>
              <input
                type="text"
                required
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="e.g., NorthStar Cloud Services"
                className="w-full rounded-lg bg-[#090d16] border border-white/[0.1] focus:border-sky-500/60 focus:outline-none px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600"
              />
            </div>

            <div className="sm:col-span-3 space-y-1">
              <label className="text-[11px] font-mono text-slate-400 block">
                Exact Identifier
              </label>
              <input
                type="text"
                required
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder={activeMeta.placeholder}
                className="w-full rounded-lg bg-[#090d16] border border-white/[0.1] focus:border-sky-500/60 focus:outline-none px-3 py-2 text-xs font-mono text-slate-100 placeholder:text-slate-600"
              />
            </div>

            <div className="sm:col-span-2 space-y-1">
              <label className="text-[11px] font-mono text-slate-400 block">
                Max Amount ($)
              </label>
              <input
                type="number"
                min="0"
                step="0.01"
                disabled={entityType !== 'vendor_iban'}
                value={entityType === 'vendor_iban' ? maxAmount : ''}
                onChange={(e) => setMaxAmount(e.target.value)}
                placeholder={entityType === 'vendor_iban' ? '2000' : 'N/A'}
                className="w-full rounded-lg bg-[#090d16] border border-white/[0.1] focus:border-sky-500/60 focus:outline-none px-3 py-2 text-xs font-mono text-slate-100 placeholder:text-slate-600 disabled:opacity-40"
              />
            </div>

            <div className="sm:col-span-1">
              <button
                type="submit"
                disabled={submitting || !label.trim() || !identifier.trim()}
                className="w-full py-2 px-3 rounded-lg bg-sky-500 hover:bg-sky-400 disabled:bg-slate-800 disabled:text-slate-500 text-slate-950 font-semibold text-xs inline-flex items-center justify-center gap-1 transition cursor-pointer disabled:cursor-not-allowed"
              >
                <Plus className="w-3.5 h-3.5" />
                Add
              </button>
            </div>
          </form>

          {formError && (
            <div className="rounded-lg bg-rose-500/10 border border-rose-500/30 px-3 py-2 text-xs text-rose-300">
              {formError}
            </div>
          )}
        </section>

        {error && (
          <div className="rounded-xl bg-rose-500/10 border border-rose-500/30 px-4 py-3 text-xs text-rose-300">
            {error}
          </div>
        )}

        {/* Registry Table */}
        <section className="rounded-xl border border-white/[0.08] bg-slate-900/90 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/[0.08] bg-[#090d16]/80 text-[11px] font-mono uppercase tracking-wider text-slate-400">
                  <th className="py-3 px-4">Type</th>
                  <th className="py-3 px-4">Label</th>
                  <th className="py-3 px-4">Identifier</th>
                  <th className="py-3 px-4">Max Amount Cap</th>
                  <th className="py-3 px-4">Active</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06] text-xs">
                {loading ? (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-slate-400 font-mono">
                      Loading trusted registry entries…
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-slate-400">
                      No trusted registry entries found. Add one above to whitelist verified vendors or recipients.
                    </td>
                  </tr>
                ) : (
                  items.map((item) => {
                    const meta = ENTITY_META[item.entity_type] || ENTITY_META.vendor_iban;
                    const Icon = meta.icon;
                    const isBusy = busyId === item.id;

                    return (
                      <tr
                        key={item.id}
                        className={`transition ${
                          item.active ? 'hover:bg-white/[0.02]' : 'opacity-60 bg-[#090d16]/40'
                        }`}
                      >
                        <td className="py-3 px-4 whitespace-nowrap">
                          <span
                            className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded border text-[11px] font-mono ${meta.badge}`}
                          >
                            <Icon className="w-3 h-3" />
                            {item.entity_type}
                          </span>
                        </td>
                        <td className="py-3 px-4 font-medium text-slate-100">
                          {item.label}
                        </td>
                        <td className="py-3 px-4 font-mono text-sky-200">
                          {item.identifier}
                        </td>
                        <td className="py-3 px-4 font-mono text-slate-300">
                          {item.max_amount != null
                            ? `$${Number(item.max_amount).toLocaleString(undefined, {
                                minimumFractionDigits: 2,
                                maximumFractionDigits: 2,
                              })}`
                            : '—'}
                        </td>
                        <td className="py-3 px-4">
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => handleToggleActive(item)}
                            aria-label={`Toggle active status for ${item.label}`}
                            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-mono border transition cursor-pointer disabled:opacity-50 ${
                              item.active
                                ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25'
                                : 'bg-slate-800 border-slate-700 text-slate-400 hover:text-slate-200'
                            }`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                item.active ? 'bg-emerald-400' : 'bg-slate-500'
                              }`}
                            />
                            {item.active ? 'Active' : 'Paused'}
                          </button>
                        </td>
                        <td className="py-3 px-4 text-right">
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => handleDelete(item.id)}
                            title="Delete entry"
                            className="p-1.5 rounded-md text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 border border-transparent hover:border-rose-500/30 transition cursor-pointer disabled:opacity-50"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
