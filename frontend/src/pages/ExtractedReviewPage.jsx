import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  CopyCheck,
  Loader2,
  Save,
  Send,
  ShieldAlert,
} from "lucide-react";
import { claimsAPI, extractErrorMessage, verificationAPI } from "../services/api";
import { EXPENSE_CATEGORIES, StatusBadge } from "../components/StatusBadge";
import { ReceiptPreview } from "../components/ReceiptPreview";
import { useToast } from "../context/ToastContext";

export function ExtractedReviewPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const [claim, setClaim] = useState(null);
  const [form, setForm] = useState({
    merchant_name: "",
    receipt_number: "",
    receipt_date: "",
    total_amount: "",
    currency: "INR",
    tax_amount: "",
    expense_purpose: "",
    expense_category: "Other",
    payment_method: "",
    comments: "",
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const populateForm = (data) => {
    setClaim(data);
    setForm({
      merchant_name: data.merchant_name || "",
      receipt_number: data.receipt_number || "",
      receipt_date: data.receipt_date || "",
      total_amount: data.total_amount ?? "",
      currency: data.currency || "INR",
      tax_amount: data.tax_amount ?? "",
      expense_purpose: data.expense_purpose || "",
      expense_category: data.expense_category || "Other",
      payment_method: data.payment_method || "",
      comments: "",
    });
  };

  useEffect(() => {
    setLoading(true);
    claimsAPI
      .get(id)
      .then((res) => populateForm(res.data))
      .catch((err) => setError(extractErrorMessage(err, "Failed to load claim.")))
      .finally(() => setLoading(false));
  }, [id]);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const payload = {
        merchant_name: form.merchant_name || null,
        receipt_number: form.receipt_number || null,
        receipt_date: form.receipt_date || null,
        total_amount: form.total_amount !== "" ? Number(form.total_amount) : null,
        currency: form.currency || "INR",
        tax_amount: form.tax_amount !== "" ? Number(form.tax_amount) : null,
        expense_purpose: form.expense_purpose || null,
        expense_category: form.expense_category,
        payment_method: form.payment_method || null,
        purpose_inferred: false,
        comments: form.comments || "Manual review update",
      };
      const res = await claimsAPI.update(id, payload);
      populateForm(res.data);
      showToast("Claim saved and re-validated.", "success");
    } catch (err) {
      setError(extractErrorMessage(err, "Failed to save claim."));
    } finally {
      setSaving(false);
    }
  };

  const handleSubmitClaim = async () => {
    setSubmitting(true);
    try {
      const res = await claimsAPI.submit(id);
      populateForm(res.data);
      showToast(`Claim status updated to: ${res.data.claim_status}`, "success");
      navigate(`/claims/${id}`);
    } catch (err) {
      showToast(extractErrorMessage(err, "Could not submit claim."), "error");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDuplicateDecision = async (dupId, status) => {
    try {
      await verificationAPI.reviewDuplicate(dupId, status);
      const res = await claimsAPI.get(id);
      populateForm(res.data);
      showToast(`Duplicate flag marked as ${status.replace(/_/g, " ")}.`, "info");
    } catch (err) {
      showToast(extractErrorMessage(err, "Action failed."), "error");
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }

  if (!claim) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-rose-700 text-sm">
        {error || "Claim not found."}
      </div>
    );
  }

  const openIssues = (claim.verification_issues || []).filter((i) => !i.resolved);
  const pendingDups = (claim.duplicate_checks || []).filter((d) => d.review_status === "pending");

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-2xl font-bold text-navy-800">
              Review Extracted Information (Claim #{claim.id})
            </h1>
            <StatusBadge value={claim.claim_status} />
            <StatusBadge value={claim.verification_status} />
          </div>
          <p className="text-sm text-slate-500 mt-0.5">
            Verify AI-extracted values against the original receipt, fix missing fields, and submit.
          </p>
        </div>

        <button
          type="button"
          onClick={handleSubmitClaim}
          disabled={submitting}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold shadow-sm disabled:opacity-60"
        >
          {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
          <span>Submit Claim</span>
        </button>
      </div>

      {claim.is_demo_extraction && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <strong>Demo Extraction Mode:</strong> Extracted using local OCR heuristic fallback because{" "}
          <code>GROQ_API_KEY</code> is not configured in backend environment variables. Please review carefully.
        </div>
      )}

      {claim.purpose_inferred && (
        <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900">
          <strong>AI-Inferred Purpose:</strong> The expense purpose was inferred from receipt context and is not yet marked as manually verified. Saving will confirm it.
        </div>
      )}

      {/* Verification Issues Banner */}
      {openIssues.length > 0 && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 space-y-2">
          <div className="flex items-center gap-2 text-amber-900 font-semibold text-sm">
            <ShieldAlert className="w-5 h-5 text-amber-700" />
            <span>Status: NEEDS VERIFICATION ({openIssues.length} issue{openIssues.length > 1 ? "s" : ""})</span>
          </div>
          <ul className="list-disc pl-5 text-sm text-amber-900 space-y-1">
            {openIssues.map((iss) => (
              <li key={iss.id}>
                <span className="font-medium">{iss.field_name}:</span> {iss.issue_description}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Duplicate Alerts */}
      {pendingDups.length > 0 && (
        <div className="rounded-xl border border-purple-200 bg-purple-50 p-4 space-y-3">
          <div className="flex items-center gap-2 text-purple-900 font-semibold text-sm">
            <CopyCheck className="w-5 h-5 text-purple-700" />
            <span>Possible Duplicate Receipt Detected</span>
          </div>
          {pendingDups.map((dc) => (
            <div
              key={dc.id}
              className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 bg-white rounded-lg border border-purple-200 p-3 text-xs"
            >
              <div>
                <p className="font-semibold text-slate-900">
                  Matches Claim #{dc.possible_duplicate_id} ({dc.duplicate_merchant_name || "Unknown"} •{" "}
                  {dc.duplicate_receipt_date || "No date"} • {dc.duplicate_total_amount ?? "—"})
                </p>
                <p className="text-slate-600 mt-0.5">
                  Reason: {dc.match_reason} • Similarity: {(Number(dc.similarity_score) * 100).toFixed(0)}%
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleDuplicateDecision(dc.id, "dismissed")}
                  className="px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-medium"
                >
                  Not a Duplicate
                </button>
                <button
                  type="button"
                  onClick={() => handleDuplicateDecision(dc.id, "confirmed_duplicate")}
                  className="px-2.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-medium"
                >
                  Confirm Duplicate
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Receipt Preview + OCR Text */}
        <div className="lg:col-span-5 space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <h2 className="text-sm font-semibold text-navy-800 mb-3">Receipt Preview</h2>
            <ReceiptPreview
              receiptId={claim.receipt_id}
              mimeType={claim.receipt?.mime_type}
              filename={claim.receipt?.original_filename}
              className="h-80"
            />
          </div>

          {claim.receipt?.ocr_text && (
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
              <h2 className="text-sm font-semibold text-navy-800 mb-2">OCR Text Reference</h2>
              <pre className="bg-slate-50 border border-slate-200 rounded-lg p-3 text-xs font-mono text-slate-700 whitespace-pre-wrap max-h-60 overflow-auto">
                {claim.receipt.ocr_text}
              </pre>
            </div>
          )}
        </div>

        {/* Right: Editable Form */}
        <form
          onSubmit={handleSave}
          className="lg:col-span-7 bg-white rounded-xl border border-slate-200 p-6 shadow-sm space-y-4"
        >
          <h2 className="text-base font-semibold text-navy-800 border-b border-slate-100 pb-3">
            Extracted Claim Fields
          </h2>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Merchant / Vendor Name *
              </label>
              <input
                type="text"
                value={form.merchant_name}
                onChange={(e) => setForm({ ...form, merchant_name: e.target.value })}
                placeholder="e.g. ABC Restaurant"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Receipt Number
              </label>
              <input
                type="text"
                value={form.receipt_number}
                onChange={(e) => setForm({ ...form, receipt_number: e.target.value })}
                placeholder="e.g. RCP1025"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Receipt Date (YYYY-MM-DD) *
              </label>
              <input
                type="date"
                value={form.receipt_date}
                onChange={(e) => setForm({ ...form, receipt_date: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Expense Category *
              </label>
              <select
                value={form.expense_category}
                onChange={(e) => setForm({ ...form, expense_category: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none bg-white"
              >
                {EXPENSE_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Total Amount *
              </label>
              <input
                type="number"
                step="0.01"
                value={form.total_amount}
                onChange={(e) => setForm({ ...form, total_amount: e.target.value })}
                placeholder="0.00"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Currency
              </label>
              <select
                value={form.currency}
                onChange={(e) => setForm({ ...form, currency: e.target.value })}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none bg-white"
              >
                <option value="INR">INR (₹)</option>
                <option value="USD">USD ($)</option>
                <option value="EUR">EUR (€)</option>
                <option value="GBP">GBP (£)</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Tax Amount
              </label>
              <input
                type="number"
                step="0.01"
                value={form.tax_amount}
                onChange={(e) => setForm({ ...form, tax_amount: e.target.value })}
                placeholder="0.00"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Payment Method
              </label>
              <input
                type="text"
                value={form.payment_method}
                onChange={(e) => setForm({ ...form, payment_method: e.target.value })}
                placeholder="UPI, Credit Card, Cash..."
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Expense Purpose *
            </label>
            <input
              type="text"
              value={form.expense_purpose}
              onChange={(e) => setForm({ ...form, expense_purpose: e.target.value })}
              placeholder="e.g. Client lunch meeting"
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
            />
          </div>

          {claim.items?.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-slate-700 mb-1.5">Extracted Line Items</p>
              <div className="rounded-lg border border-slate-200 overflow-hidden">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-3 py-2">Description</th>
                      <th className="px-3 py-2">Qty</th>
                      <th className="px-3 py-2 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {claim.items.map((it, idx) => (
                      <tr key={idx}>
                        <td className="px-3 py-2 text-slate-800">{it.description}</td>
                        <td className="px-3 py-2 text-slate-600">{it.quantity ?? 1}</td>
                        <td className="px-3 py-2 text-right font-medium">
                          {it.total_price ?? it.unit_price ?? "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Verification / Edit Note
            </label>
            <input
              type="text"
              value={form.comments}
              onChange={(e) => setForm({ ...form, comments: e.target.value })}
              placeholder="Optional comment for audit trail"
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
            />
          </div>

          <div className="pt-2 flex items-center justify-end gap-3">
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-sm font-semibold disabled:opacity-60"
            >
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              <span>{saving ? "Saving..." : "Save & Re-validate"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
