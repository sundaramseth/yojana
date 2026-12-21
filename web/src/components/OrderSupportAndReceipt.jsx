import { useState } from 'react';
import { LifeBuoy, Receipt, RotateCcw, Send } from 'lucide-react';
import { api } from '../api';

export default function OrderSupportAndReceipt({ order, userToken = '', lang = 'hi', onOrderRefresh }) {
  const [receipt, setReceipt] = useState(null);
  const [showSupport, setShowSupport] = useState(false);
  const [supportForm, setSupportForm] = useState({ category: 'PAYMENT', subject: '', message: '' });
  const [refundReason, setRefundReason] = useState('');
  const [showRefund, setShowRefund] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  if (!order) return null;
  const pendingActions = order.pending_actions || [];

  const handleLoadReceipt = async () => {
    setBusy(true);
    setError('');
    try {
      const r = await api.getPaymentReceipt(order.tracking_code, { token: userToken });
      setReceipt(r);
    } catch (e) {
      setError(e.message || 'Could not load receipt.');
    } finally {
      setBusy(false);
    }
  };

  const handleRefundRequest = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api.requestPaymentRefund(
        order.tracking_code,
        refundReason.trim() || 'Citizen requested refund',
        { token: userToken }
      );
      setShowRefund(false);
      setRefundReason('');
      setNotice(lang === 'hi' ? 'रिफंड अनुरोध दर्ज हो गया है।' : 'Refund request submitted for admin review.');
      onOrderRefresh?.();
    } catch (err) {
      setError(err.message || 'Refund request failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleSupportSubmit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api.createSupportTicket(
        {
          tracking_code: order.tracking_code,
          citizen_name: order.citizen_name,
          citizen_phone: order.citizen_phone,
          category: supportForm.category,
          subject: supportForm.subject,
          message: supportForm.message,
        },
        userToken
      );
      setShowSupport(false);
      setSupportForm({ category: 'PAYMENT', subject: '', message: '' });
      setNotice(lang === 'hi' ? 'सहायता अनुरोध भेज दिया गया है।' : 'Support request submitted successfully.');
    } catch (err) {
      setError(err.message || 'Could not submit support ticket.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-[#F8FAFC] border border-[#E2E8F0] rounded-2xl p-4 space-y-3">
      {/* Granular Workflow Status & Submission Reference */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-bold text-[#0F172A]">
            {lang === 'hi' ? 'वर्कफ़्लो स्थिति:' : 'Workflow Status:'}
          </span>
          <span className="px-2.5 py-0.5 rounded-full bg-blue-100 text-blue-900 border border-blue-200 font-mono font-bold">
            {order.workflow_status || 'DRAFT'}
          </span>
          {order.refund_status && order.refund_status !== 'NONE' && (
            <span className="px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-950 border border-amber-300 font-mono font-bold">
              Refund: {order.refund_status}
            </span>
          )}
        </div>
        {order.portal_reference_no && (
          <div className="text-xs font-bold text-[#15803D] font-mono">
            {lang === 'hi' ? 'पोर्टल संदर्भ:' : 'Portal Ref:'} {order.portal_reference_no}
          </div>
        )}
      </div>

      {/* Pending Actions */}
      {pendingActions.length > 0 && (
        <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-950 space-y-1">
          <div className="font-bold">{lang === 'hi' ? 'बाकी कार्य:' : 'Pending Actions:'}</div>
          <ul className="list-disc pl-4 space-y-0.5">
            {pendingActions.map((a) => (
              <li key={a.code}>{lang === 'hi' ? a.label_hi : a.label_en}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Buttons */}
      <div className="flex flex-wrap gap-2">
        {['PAID', 'REFUNDED'].includes(order.payment_status) && (
          <button
            type="button"
            disabled={busy}
            onClick={handleLoadReceipt}
            className="inline-flex items-center gap-1.5 px-3 min-h-[36px] rounded-xl text-xs font-bold bg-[#15803D] text-white"
          >
            <Receipt className="w-3.5 h-3.5" />
            {lang === 'hi' ? '₹50 पेमेंट रसीद देखें' : 'View ₹50 Payment Receipt'}
          </button>
        )}
        {order.payment_status === 'PAID' && (!order.refund_status || order.refund_status === 'NONE') && (
          <button
            type="button"
            onClick={() => setShowRefund((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3 min-h-[36px] rounded-xl text-xs font-bold bg-white border border-amber-400 text-amber-900"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            {lang === 'hi' ? 'रिफंड अनुरोध' : 'Request Refund'}
          </button>
        )}
        <button
          type="button"
          onClick={() => setShowSupport((v) => !v)}
          className="inline-flex items-center gap-1.5 px-3 min-h-[36px] rounded-xl text-xs font-bold bg-white border border-[#CBD5E1] text-[#0F172A]"
        >
          <LifeBuoy className="w-3.5 h-3.5 text-[#1D4ED8]" />
          {lang === 'hi' ? 'सहायता / सपोर्ट' : 'Need Help? Support'}
        </button>
      </div>

      {error && <div className="text-xs font-bold text-rose-700">{error}</div>}
      {notice && <div className="text-xs font-bold text-[#15803D]">{notice}</div>}

      {/* Structured Payment Receipt */}
      {receipt && (
        <div className="p-3.5 rounded-xl bg-white border border-green-300 text-xs space-y-1">
          <div className="font-bold text-[#15803D] flex justify-between">
            <span>{receipt.merchant_name} — {receipt.receipt_no}</span>
            <span>₹{receipt.amount_inr} ({receipt.payment_status})</span>
          </div>
          <div className="text-[#334155]">Scheme: {receipt.scheme_name_en}</div>
          <div className="font-mono text-[11px] text-[#475569]">
            Provider: {receipt.provider} | Ref: {receipt.payment_ref || '—'} | Refund: {receipt.refund_status}
          </div>
          <div className="text-[10px] text-[#64748B] pt-1">{receipt.disclaimer_en}</div>
        </div>
      )}

      {/* Refund Request Form */}
      {showRefund && (
        <form onSubmit={handleRefundRequest} className="p-3 rounded-xl bg-white border border-amber-300 space-y-2 text-xs">
          <input
            required
            type="text"
            placeholder={lang === 'hi' ? 'रिफंड का कारण लिखें' : 'Reason for refund request'}
            value={refundReason}
            onChange={(e) => setRefundReason(e.target.value)}
            className="w-full rounded-lg border border-[#CBD5E1] px-3 min-h-[38px]"
          />
          <button disabled={busy} type="submit" className="px-4 py-1.5 rounded-lg bg-[#EA580C] text-white font-bold">
            {lang === 'hi' ? 'रिफंड अनुरोध भेजें' : 'Submit Refund Request'}
          </button>
        </form>
      )}

      {/* Support Form */}
      {showSupport && (
        <form onSubmit={handleSupportSubmit} className="p-3 rounded-xl bg-white border border-blue-200 space-y-2 text-xs">
          <select
            value={supportForm.category}
            onChange={(e) => setSupportForm({ ...supportForm, category: e.target.value })}
            className="rounded-lg border border-[#CBD5E1] px-2.5 min-h-[36px] bg-white"
          >
            <option value="PAYMENT">Payment / भुगतान</option>
            <option value="APPLICATION">Application / आवेदन</option>
            <option value="DOCUMENT">Document / दस्तावेज़</option>
            <option value="PORTAL">Portal / पोर्टल</option>
            <option value="OTHER">Other / अन्य</option>
          </select>
          <input
            required
            type="text"
            placeholder={lang === 'hi' ? 'विषय (Subject)' : 'Subject'}
            value={supportForm.subject}
            onChange={(e) => setSupportForm({ ...supportForm, subject: e.target.value })}
            className="w-full rounded-lg border border-[#CBD5E1] px-3 min-h-[38px]"
          />
          <textarea
            required
            rows={2}
            placeholder={lang === 'hi' ? 'अपनी समस्या लिखें...' : 'Describe your issue...'}
            value={supportForm.message}
            onChange={(e) => setSupportForm({ ...supportForm, message: e.target.value })}
            className="w-full rounded-lg border border-[#CBD5E1] px-3 py-2"
          />
          <button disabled={busy} type="submit" className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-[#1D4ED8] text-white font-bold">
            <Send className="w-3.5 h-3.5" />
            {lang === 'hi' ? 'सपोर्ट टिकट भेजें' : 'Send Support Request'}
          </button>
        </form>
      )}
    </div>
  );
}
