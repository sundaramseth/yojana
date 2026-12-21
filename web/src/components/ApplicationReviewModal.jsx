import { useState } from 'react';
import { AlertTriangle, CheckCircle2, ShieldAlert, X } from 'lucide-react';
import { api } from '../api';

const FLAG_STYLE = {
  MISSING_VALUE: 'bg-rose-100 text-rose-900 border-rose-300',
  MISSING_DOCUMENT: 'bg-rose-100 text-rose-900 border-rose-300',
  FORMAT_ERROR: 'bg-rose-100 text-rose-900 border-rose-300',
  PORTAL_VALIDATION_ERROR: 'bg-rose-100 text-rose-900 border-rose-300',
  CONFLICTING_VALUE: 'bg-amber-100 text-amber-950 border-amber-300',
  LOW_CONFIDENCE: 'bg-amber-100 text-amber-950 border-amber-300',
  USER_ONLY: 'bg-blue-100 text-blue-900 border-blue-300',
};

export default function ApplicationReviewModal({
  verification,
  sessionId,
  trackingCode,
  userToken = '',
  lang = 'hi',
  onClose,
  onApproved,
}) {
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  if (!verification) return null;
  const rows = verification.comparison_rows || [];
  const issues = verification.issues || [];

  const handleApprove = async () => {
    if (!accepted) {
      setError(
        lang === 'hi'
          ? 'स्वीकृति देने से पहले कृपया नीचे का चेकबॉक्स चुनें।'
          : 'Please tick the explicit confirmation checkbox before approving.'
      );
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await api.automationApproveReview(
        sessionId,
        verification.review_snapshot_hash,
        true,
        trackingCode,
        { token: userToken }
      );
      onApproved?.(res);
    } catch (e) {
      setError(e.message || 'Approval failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-3 sm:p-6">
      <div className="bg-white rounded-2xl shadow-2xl max-w-4xl w-full max-h-[90vh] flex flex-col overflow-hidden border border-[#E2E8F0]">
        {/* Header */}
        <div className="px-5 py-4 bg-[#1D4ED8] text-white flex items-center justify-between gap-3">
          <div>
            <div className="font-bold text-base">
              {lang === 'hi' ? 'अंतिम आवेदन समीक्षा (3-तरफ़ा मिलान)' : 'Application Review (3-Way Verification)'}
            </div>
            <div className="text-xs text-blue-100 font-mono">
              Hash: {String(verification.review_snapshot_hash || '').slice(0, 16)}…
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-blue-800"
            aria-label="Close review modal"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 overflow-y-auto space-y-4">
          {issues.length > 0 ? (
            <div className="space-y-2">
              {issues.map((iss, idx) => (
                <div
                  key={`${iss.code}-${idx}`}
                  className={`p-3 rounded-xl border text-xs flex items-start gap-2 ${
                    iss.severity === 'ERROR'
                      ? 'bg-rose-50 border-rose-200 text-rose-900'
                      : 'bg-amber-50 border-amber-200 text-amber-950'
                  }`}
                >
                  {iss.severity === 'ERROR' ? (
                    <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
                  ) : (
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                  )}
                  <div>
                    <span className="font-bold mr-1.5">[{iss.code}]</span>
                    {iss.message}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="p-3 rounded-xl bg-green-50 border border-green-200 text-xs font-semibold text-[#15803D] flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4" />
              {lang === 'hi'
                ? 'कोई त्रुटि या टकराव नहीं मिला — कृपया सभी मान जाँचकर स्वीकृति दें।'
                : 'No errors or conflicts detected — review each value below before approving.'}
            </div>
          )}

          {/* 3-Way Comparison Table */}
          <div className="overflow-x-auto border border-[#E2E8F0] rounded-xl">
            <table className="w-full text-xs text-left border-collapse">
              <thead className="bg-[#F8FAFC] text-[#334155]">
                <tr>
                  <th className="p-2.5 border-b border-[#E2E8F0]">{lang === 'hi' ? 'फ़ील्ड' : 'Field'}</th>
                  <th className="p-2.5 border-b border-[#E2E8F0]">{lang === 'hi' ? 'स्रोत दस्तावेज़' : 'Source Document'}</th>
                  <th className="p-2.5 border-b border-[#E2E8F0]">{lang === 'hi' ? 'प्रोफाइल मान' : 'Profile Value'}</th>
                  <th className="p-2.5 border-b border-[#E2E8F0]">{lang === 'hi' ? 'लाइव फ़ॉर्म मान' : 'Live Form Value'}</th>
                  <th className="p-2.5 border-b border-[#E2E8F0]">{lang === 'hi' ? 'स्थिति' : 'Flags'}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.field_id} className="border-b border-[#F1F5F9] last:border-b-0">
                    <td className="p-2.5 font-semibold text-[#0F172A]">
                      {r.label}
                      {r.required && <span className="text-rose-600 ml-0.5">*</span>}
                      <div className="text-[10px] text-[#64748B] font-normal">
                        {r.control_type} · {Math.round((r.confidence || 0) * 100)}%
                      </div>
                    </td>
                    <td className="p-2.5 text-[#334155]">
                      {r.source_document_value || <span className="text-slate-400">—</span>}
                      {r.source_document_name && (
                        <div className="text-[10px] text-[#64748B]">{r.source_document_name}</div>
                      )}
                    </td>
                    <td className="p-2.5 text-[#334155]">
                      {r.profile_value || <span className="text-slate-400">—</span>}
                    </td>
                    <td className="p-2.5 font-mono text-[#0F172A]">
                      {r.form_value || <span className="text-slate-400">—</span>}
                    </td>
                    <td className="p-2.5">
                      <div className="flex flex-wrap gap-1">
                        {(r.flags || []).length === 0 ? (
                          <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-green-100 text-green-800 border border-green-300">
                            OK
                          </span>
                        ) : (
                          r.flags.map((fl) => (
                            <span
                              key={fl}
                              className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${
                                FLAG_STYLE[fl] || 'bg-slate-100 text-slate-800 border-slate-300'
                              }`}
                            >
                              {fl}
                            </span>
                          ))
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {error && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-bold text-rose-800">
              {error}
            </div>
          )}

          {/* Mandatory Explicit User Confirmation */}
          <label className="flex items-start gap-2.5 p-3.5 rounded-xl bg-blue-50 border border-blue-200 text-xs text-[#0F172A] cursor-pointer">
            <input
              type="checkbox"
              checked={accepted}
              onChange={(e) => {
                setAccepted(e.target.checked);
                setError('');
              }}
              className="mt-0.5 w-4 h-4 accent-[#15803D]"
            />
            <span>
              {lang === 'hi'
                ? verification.approval_statement_hi
                : verification.approval_statement_en}
              <strong className="block mt-1 text-[#1D4ED8]">
                {lang === 'hi'
                  ? 'एजेंट आपकी स्पष्ट अनुमति के बिना कभी भी अंतिम सबमिट नहीं करेगा।'
                  : 'The agent will NEVER perform final submission without your explicit click.'}
              </strong>
            </span>
          </label>
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 bg-[#F8FAFC] border-t border-[#E2E8F0] flex flex-wrap justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="px-4 min-h-[40px] rounded-xl text-xs font-semibold border border-[#CBD5E1] bg-white text-[#334155]"
          >
            {lang === 'hi' ? 'बंद करें' : 'Close'}
          </button>
          <button
            type="button"
            disabled={busy || !accepted}
            onClick={handleApprove}
            className="px-5 min-h-[40px] rounded-xl text-xs font-bold bg-[#15803D] hover:bg-green-800 disabled:opacity-50 text-white"
          >
            {busy
              ? '...'
              : lang === 'hi'
              ? 'समीक्षा स्वीकृत करें'
              : 'Approve Reviewed Application'}
          </button>
        </div>
      </div>
    </div>
  );
}
