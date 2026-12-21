import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BookOpen,
  Globe,
  IndianRupee,
  LifeBuoy,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { api } from '../api';

const ADMIN_TABS = [
  { id: 'overview', labelEn: 'Overview', labelHi: 'सारांश', icon: Activity },
  { id: 'payments', labelEn: 'Payments & Refunds', labelHi: 'भुगतान व रिफंड', icon: IndianRupee },
  { id: 'failed', labelEn: 'Failed / Manual', labelHi: 'विफल / मैनुअल', icon: AlertTriangle },
  { id: 'schemes', labelEn: 'Schemes', labelHi: 'योजनाएँ', icon: BookOpen },
  { id: 'portals', labelEn: 'Portals', labelHi: 'पोर्टल नीति', icon: Globe },
  { id: 'support', labelEn: 'Support', labelHi: 'सहायता', icon: LifeBuoy },
  { id: 'audit', labelEn: 'Audit Logs', labelHi: 'ऑडिट लॉग', icon: ShieldCheck },
];

export default function AdminConsolePanels({ token, lang = 'hi' }) {
  const [tab, setTab] = useState('overview');
  const [overview, setOverview] = useState(null);
  const [paymentsData, setPaymentsData] = useState({ transactions: [], refunds: [] });
  const [failedApps, setFailedApps] = useState([]);
  const [schemes, setSchemes] = useState([]);
  const [portals, setPortals] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const loadTab = useCallback(
    async (active = tab) => {
      if (!token) return;
      setLoading(true);
      setErr('');
      try {
        if (active === 'overview') {
          setOverview(await api.adminOverview(token));
        } else if (active === 'payments') {
          setPaymentsData(await api.adminListPayments('ALL', token));
        } else if (active === 'failed') {
          setFailedApps(await api.adminListFailedApps(token));
        } else if (active === 'schemes') {
          setSchemes(await api.adminListSchemes(token));
        } else if (active === 'portals') {
          setPortals(await api.adminListPortals(token));
        } else if (active === 'support') {
          setTickets(await api.adminListSupport('ALL', token));
        } else if (active === 'audit') {
          setAuditLogs(await api.adminAuditLogs(token, 100));
        }
      } catch (e) {
        setErr(e.message || 'Admin request failed.');
      } finally {
        setLoading(false);
      }
    },
    [token, tab]
  );

  useEffect(() => {
    loadTab(tab);
  }, [tab, loadTab]);

  const flash = (text) => {
    setMsg(text);
    setTimeout(() => setMsg(''), 3000);
  };

  return (
    <div className="bg-white rounded-2xl border border-[#CBD5E1] shadow-sm p-4 sm:p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-bold text-base text-[#1D4ED8] flex items-center gap-2">
          <ShieldCheck className="w-5 h-5" />
          {lang === 'hi' ? 'एडमिन कंट्रोल पैनल (RBAC सुरक्षित)' : 'Admin Control Panel (RBAC Protected)'}
        </div>
        <button
          type="button"
          onClick={() => loadTab(tab)}
          className="inline-flex items-center gap-1 text-xs font-bold px-3 min-h-[34px] rounded-lg border border-[#CBD5E1] hover:bg-slate-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          {lang === 'hi' ? 'रिफ्रेश' : 'Refresh'}
        </button>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-[#E2E8F0] pb-3">
        {ADMIN_TABS.map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-1.5 px-3 min-h-[36px] rounded-xl text-xs font-bold transition ${
                active ? 'bg-[#1D4ED8] text-white' : 'bg-[#F1F5F9] text-[#334155] hover:bg-slate-200'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {lang === 'hi' ? t.labelHi : t.labelEn}
            </button>
          );
        })}
      </div>

      {err && <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-xs font-bold text-rose-800">{err}</div>}
      {msg && <div className="p-2.5 rounded-xl bg-green-50 border border-green-200 text-xs font-bold text-[#15803D]">{msg}</div>}

      {/* OVERVIEW */}
      {tab === 'overview' && overview && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            {[
              { label: lang === 'hi' ? 'कुल आवेदन' : 'Applications', val: overview.applications_total },
              { label: lang === 'hi' ? 'सफल भुगतान' : 'Paid Count', val: overview.payments?.paid_count },
              { label: lang === 'hi' ? 'कुल राजस्व' : 'Revenue', val: `₹${overview.payments?.paid_revenue_inr || 0}` },
              { label: lang === 'hi' ? 'विफल भुगतान' : 'Failed Payments', val: overview.payments?.failed_count },
              { label: lang === 'hi' ? 'लंबित रिफंड' : 'Pending Refunds', val: overview.payments?.pending_refund_requests },
              { label: lang === 'hi' ? 'सक्रिय टिकट' : 'Open Support', val: overview.open_support_requests },
            ].map((k) => (
              <div key={k.label} className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <div className="text-[11px] font-semibold text-[#64748B]">{k.label}</div>
                <div className="text-xl font-bold text-[#0F172A] mt-0.5">{k.val ?? 0}</div>
              </div>
            ))}
          </div>
          <div className="text-xs text-[#475569] flex flex-wrap gap-2">
            {Object.entries(overview.applications_by_workflow_status || {}).map(([st, cnt]) => (
              <span key={st} className="px-2.5 py-1 rounded-lg bg-slate-100 border border-slate-200 font-mono">
                {st}: <strong>{cnt}</strong>
              </span>
            ))}
          </div>
        </div>
      )}

      {/* PAYMENTS & REFUNDS */}
      {tab === 'payments' && (
        <div className="space-y-4">
          <div className="font-bold text-xs text-[#0F172A]">
            {lang === 'hi' ? `रिफंड अनुरोध (${paymentsData.refunds.length})` : `Refund Requests (${paymentsData.refunds.length})`}
          </div>
          {paymentsData.refunds.length > 0 && (
            <div className="space-y-2">
              {paymentsData.refunds.map((r) => (
                <div key={r.id} className="p-3 rounded-xl border border-amber-200 bg-amber-50/50 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div>
                    <div className="font-bold font-mono">{r.tracking_code} — ₹{r.amount_inr} [{r.status}]</div>
                    <div className="text-[#475569]">{r.reason}</div>
                  </div>
                  {r.status === 'REQUESTED' && (
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={async () => {
                          await api.adminProcessRefund(r.id, { status: 'PROCESSED', admin_note: 'Approved by admin' }, token);
                          flash('Refund processed.');
                          loadTab('payments');
                        }}
                        className="px-3 py-1.5 rounded-lg bg-[#15803D] text-white font-bold"
                      >
                        Process Refund
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.adminProcessRefund(r.id, { status: 'FAILED', admin_note: 'Rejected by admin' }, token);
                          flash('Refund marked failed.');
                          loadTab('payments');
                        }}
                        className="px-3 py-1.5 rounded-lg bg-rose-600 text-white font-bold"
                      >
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          <div className="overflow-x-auto border border-[#E2E8F0] rounded-xl">
            <table className="w-full text-xs text-left">
              <thead className="bg-[#F8FAFC] text-[#334155]">
                <tr>
                  <th className="p-2.5">Tracking</th>
                  <th className="p-2.5">Provider</th>
                  <th className="p-2.5">Amount</th>
                  <th className="p-2.5">Status</th>
                  <th className="p-2.5">Order / Payment ID</th>
                </tr>
              </thead>
              <tbody>
                {paymentsData.transactions.map((tx) => (
                  <tr key={tx.id} className="border-t border-[#F1F5F9]">
                    <td className="p-2.5 font-mono font-semibold">{tx.tracking_code}</td>
                    <td className="p-2.5">{tx.provider}</td>
                    <td className="p-2.5">₹{tx.amount_inr}</td>
                    <td className="p-2.5 font-bold">{tx.status}</td>
                    <td className="p-2.5 font-mono text-[11px]">{tx.provider_order_id} / {tx.provider_payment_id || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* FAILED / MANUAL ASSISTANCE */}
      {tab === 'failed' && (
        <div className="space-y-2 text-xs">
          {failedApps.length === 0 ? (
            <div className="p-4 text-[#64748B]">No failed or manual-assistance applications.</div>
          ) : (
            failedApps.map((o) => (
              <div key={o.tracking_code} className="p-3 rounded-xl border border-rose-200 bg-rose-50/40 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-bold font-mono">{o.tracking_code} — {o.scheme_name_en || o.scheme_id}</div>
                  <div className="text-[#475569]">Workflow: {o.workflow_status} | Payment: {o.payment_status}</div>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    await api.adminUpdateWorkflowStatus(o.tracking_code, { workflow_status: 'MANUAL_ASSISTANCE_REQUIRED', note_hi: 'एडमिन द्वारा मैनुअल सहायता हेतु चिह्नित' }, token);
                    flash('Marked for manual assistance.');
                    loadTab('failed');
                  }}
                  className="px-3 py-1.5 rounded-lg bg-[#EA580C] text-white font-bold"
                >
                  Mark Manual Assistance
                </button>
              </div>
            ))
          )}
        </div>
      )}

      {/* SCHEMES */}
      {tab === 'schemes' && (
        <div className="overflow-x-auto border border-[#E2E8F0] rounded-xl">
          <table className="w-full text-xs text-left">
            <thead className="bg-[#F8FAFC] text-[#334155]">
              <tr>
                <th className="p-2.5">Scheme</th>
                <th className="p-2.5">State</th>
                <th className="p-2.5">Fee</th>
                <th className="p-2.5">Automation Policy</th>
                <th className="p-2.5">Active</th>
              </tr>
            </thead>
            <tbody>
              {schemes.map((s) => (
                <tr key={s.id} className="border-t border-[#F1F5F9]">
                  <td className="p-2.5 font-semibold">{s.name_en}</td>
                  <td className="p-2.5">{s.state_code}</td>
                  <td className="p-2.5">₹{s.agent_fee_inr}</td>
                  <td className="p-2.5">
                    <select
                      value={s.automation_policy}
                      onChange={async (e) => {
                        await api.adminUpdateScheme(s.id, { automation_policy: e.target.value }, token);
                        flash(`Updated ${s.id}`);
                        loadTab('schemes');
                      }}
                      className="rounded-lg border border-[#CBD5E1] px-2 py-1 bg-white"
                    >
                      <option value="GUIDED_MANUAL_ONLY">GUIDED_MANUAL_ONLY</option>
                      <option value="PERMITTED_ASSISTED">PERMITTED_ASSISTED</option>
                      <option value="BLOCKED">BLOCKED</option>
                    </select>
                  </td>
                  <td className="p-2.5">
                    <button
                      type="button"
                      onClick={async () => {
                        await api.adminUpdateScheme(s.id, { is_active: !s.is_active }, token);
                        loadTab('schemes');
                      }}
                      className={`px-2.5 py-1 rounded-lg font-bold ${s.is_active ? 'bg-green-100 text-green-900' : 'bg-slate-200 text-slate-700'}`}
                    >
                      {s.is_active ? 'Active' : 'Disabled'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* PORTAL CONFIGS */}
      {tab === 'portals' && (
        <div className="space-y-2.5 text-xs">
          {portals.map((p) => (
            <div key={p.portal_id} className="p-3.5 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="font-bold">{p.name_en}</div>
                <div className="text-[#475569] font-mono text-[11px]">{p.official_url}</div>
              </div>
              <select
                value={p.automation_policy}
                onChange={async (e) => {
                  await api.adminUpdatePortal(p.portal_id, { automation_policy: e.target.value, enabled: p.enabled, notes: p.notes }, token);
                  flash(`Updated portal ${p.portal_id}`);
                  loadTab('portals');
                }}
                className="rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 bg-white font-semibold"
              >
                <option value="GUIDED_MANUAL_ONLY">GUIDED_MANUAL_ONLY</option>
                <option value="PERMITTED_ASSISTED">PERMITTED_ASSISTED</option>
                <option value="MOCK_TEST_PERMITTED">MOCK_TEST_PERMITTED</option>
                <option value="BLOCKED">BLOCKED</option>
              </select>
            </div>
          ))}
        </div>
      )}

      {/* SUPPORT REQUESTS */}
      {tab === 'support' && (
        <div className="space-y-2 text-xs">
          {tickets.length === 0 ? (
            <div className="p-4 text-[#64748B]">No support requests yet.</div>
          ) : (
            tickets.map((t) => (
              <div key={t.id} className="p-3 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] flex flex-wrap items-start justify-between gap-2">
                <div className="space-y-1">
                  <div className="font-bold">[{t.category}] {t.subject} <span className="font-mono text-[#1D4ED8]">({t.status})</span></div>
                  <div className="text-[#334155]">{t.message}</div>
                  <div className="text-[11px] text-[#64748B]">{t.citizen_name} ({t.citizen_phone}) {t.tracking_code ? `· ${t.tracking_code}` : ''}</div>
                </div>
                {t.status !== 'RESOLVED' && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.adminUpdateSupport(t.id, { status: 'RESOLVED', admin_note: 'Resolved via admin console.' }, token);
                      flash('Ticket resolved.');
                      loadTab('support');
                    }}
                    className="px-3 py-1.5 rounded-lg bg-[#15803D] text-white font-bold"
                  >
                    Resolve
                  </button>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {/* AUDIT LOGS */}
      {tab === 'audit' && (
        <div className="overflow-x-auto border border-[#E2E8F0] rounded-xl max-h-96 overflow-y-auto">
          <table className="w-full text-[11px] text-left">
            <thead className="bg-[#F8FAFC] text-[#334155] sticky top-0">
              <tr>
                <th className="p-2">Time</th>
                <th className="p-2">Actor</th>
                <th className="p-2">Action</th>
                <th className="p-2">Target</th>
              </tr>
            </thead>
            <tbody>
              {auditLogs.map((l) => (
                <tr key={l.id} className="border-t border-[#F1F5F9]">
                  <td className="p-2 font-mono">{String(l.created_at).slice(0, 19).replace('T', ' ')}</td>
                  <td className="p-2">{l.actor_type}:{l.actor_id}</td>
                  <td className="p-2 font-bold">{l.action}</td>
                  <td className="p-2 font-mono">{l.target}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
