import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  FileSpreadsheet,
  Filter,
  Loader2,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { claimsAPI, extractErrorMessage } from "../services/api";
import { EXPENSE_CATEGORIES, formatCurrency, StatusBadge } from "../components/StatusBadge";
import { useToast } from "../context/ToastContext";

const SAMPLE_QUERIES = [
  "Show all food expenses",
  "Find receipts above ₹1,000",
  "Find transportation expenses from December",
  "Show claims from ABC Restaurant",
];

export function ClaimsListPage() {
  const navigate = useNavigate();
  const { showToast } = useToast();

  const [claims, setClaims] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);

  const [filters, setFilters] = useState({
    claim_status: "",
    category: "",
    verification_status: "",
    search: "",
  });

  // Semantic search state
  const [semanticQuery, setSemanticQuery] = useState("");
  const [semanticMode, setSemanticMode] = useState(false);
  const [semanticMeta, setSemanticMeta] = useState(null);
  const [semanticLoading, setSemanticLoading] = useState(false);

  // Manual claim modal
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newClaim, setNewClaim] = useState({
    merchant_name: "",
    receipt_number: "",
    receipt_date: "",
    total_amount: "",
    currency: "INR",
    tax_amount: "",
    expense_purpose: "",
    expense_category: "Other",
    payment_method: "",
  });
  const [creating, setCreating] = useState(false);

  const loadClaims = async (targetPage = page) => {
    setLoading(true);
    setSemanticMode(false);
    setSemanticMeta(null);
    try {
      const params = { page: targetPage, page_size: 15 };
      if (filters.claim_status) params.claim_status = filters.claim_status;
      if (filters.category) params.category = filters.category;
      if (filters.verification_status) params.verification_status = filters.verification_status;
      if (filters.search) params.search = filters.search;

      const res = await claimsAPI.list(params);
      setClaims((res.data.items || []).map((c) => ({ claim: c })));
      setTotal(res.data.total || 0);
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to load claims."), "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadClaims(page);
  }, [page, filters.claim_status, filters.category, filters.verification_status]);

  const handleSemanticSearch = async (queryOverride) => {
    const q = (queryOverride ?? semanticQuery).trim();
    if (!q) {
      loadClaims(1);
      return;
    }
    setSemanticQuery(q);
    setSemanticLoading(true);
    try {
      const res = await claimsAPI.semanticSearch(q, 25);
      setSemanticMode(true);
      setSemanticMeta({
        parsed_filters: res.data.parsed_filters,
        vector_backend: res.data.vector_backend,
      });
      setClaims(res.data.results || []);
      setTotal((res.data.results || []).length);
    } catch (err) {
      showToast(extractErrorMessage(err, "Semantic search failed."), "error");
    } finally {
      setSemanticLoading(false);
    }
  };

  const handleCreateManualClaim = async (e) => {
    e.preventDefault();
    setCreating(true);
    try {
      const res = await claimsAPI.create({
        merchant_name: newClaim.merchant_name || null,
        receipt_number: newClaim.receipt_number || null,
        receipt_date: newClaim.receipt_date || null,
        total_amount: newClaim.total_amount !== "" ? Number(newClaim.total_amount) : null,
        currency: newClaim.currency || "INR",
        tax_amount: newClaim.tax_amount !== "" ? Number(newClaim.tax_amount) : null,
        expense_purpose: newClaim.expense_purpose || null,
        expense_category: newClaim.expense_category,
        payment_method: newClaim.payment_method || null,
      });
      showToast("Manual claim created.", "success");
      setShowCreateModal(false);
      navigate(`/claims/${res.data.id}/review`);
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to create claim."), "error");
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteClaim = async (claimId) => {
    try {
      await claimsAPI.delete(claimId);
      showToast("Claim deleted.", "info");
      if (semanticMode) {
        setClaims((prev) => prev.filter((item) => item.claim.id !== claimId));
      } else {
        loadClaims(page);
      }
    } catch (err) {
      showToast(extractErrorMessage(err, "Cannot delete claim."), "error");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-navy-800">Expense Claims</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Browse, filter, or run natural-language AI semantic search across your expense claims.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => setShowCreateModal(true)}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium text-slate-700"
          >
            <Plus className="w-4 h-4" />
            <span>Manual Claim</span>
          </button>
          <Link
            to="/upload"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold shadow-sm"
          >
            <Sparkles className="w-4 h-4" />
            <span>Upload Receipt</span>
          </Link>
        </div>
      </div>

      {/* AI Semantic Search Bar */}
      <div className="bg-white rounded-xl border border-blue-200 p-4 shadow-sm space-y-3">
        <div className="flex items-center gap-2 text-xs font-semibold text-navy-800 uppercase tracking-wide">
          <Sparkles className="w-4 h-4 text-blue-600" />
          <span>AI Semantic Search (Hugging Face + ChromaDB + SQL Filters)</span>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSemanticSearch();
          }}
          className="flex flex-col sm:flex-row gap-2.5"
        >
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-3" />
            <input
              type="text"
              value={semanticQuery}
              onChange={(e) => setSemanticQuery(e.target.value)}
              placeholder='Try: "Find receipts above ₹1,000" or "Show all food expenses"'
              className="w-full pl-10 pr-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={semanticLoading}
            className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-sm font-semibold disabled:opacity-60"
          >
            {semanticLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
            <span>Smart Search</span>
          </button>
          {semanticMode && (
            <button
              type="button"
              onClick={() => {
                setSemanticQuery("");
                loadClaims(1);
              }}
              className="inline-flex items-center justify-center gap-1 px-3 py-2.5 rounded-lg border border-slate-300 text-sm text-slate-600 hover:bg-slate-50"
            >
              <X className="w-4 h-4" />
              <span>Clear</span>
            </button>
          )}
        </form>

        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-slate-400">Examples:</span>
          {SAMPLE_QUERIES.map((sq) => (
            <button
              key={sq}
              type="button"
              onClick={() => handleSemanticSearch(sq)}
              className="text-xs px-2.5 py-1 rounded-full bg-slate-100 hover:bg-blue-50 hover:text-blue-700 text-slate-600 transition-colors"
            >
              {sq}
            </button>
          ))}
        </div>

        {semanticMode && semanticMeta && (
          <div className="text-xs text-slate-600 bg-slate-50 rounded-lg px-3 py-2 border border-slate-200 flex flex-wrap gap-3">
            <span>
              <strong>Vector Store:</strong> {semanticMeta.vector_backend}
            </span>
            <span>
              <strong>Detected Filters:</strong>{" "}
              {Object.keys(semanticMeta.parsed_filters || {}).length > 0
                ? JSON.stringify(semanticMeta.parsed_filters)
                : "Pure semantic similarity"}
            </span>
          </div>
        )}
      </div>

      {/* Standard Filters */}
      {!semanticMode && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex flex-wrap items-center gap-3">
          <Filter className="w-4 h-4 text-slate-400" />
          <input
            type="text"
            value={filters.search}
            onChange={(e) => setFilters({ ...filters, search: e.target.value })}
            onKeyDown={(e) => e.key === "Enter" && loadClaims(1)}
            placeholder="Filter merchant, receipt #, purpose..."
            className="px-3 py-1.5 rounded-lg border border-slate-300 text-sm w-56 focus:ring-2 focus:ring-blue-500 focus:outline-none"
          />
          <select
            value={filters.claim_status}
            onChange={(e) => {
              setPage(1);
              setFilters({ ...filters, claim_status: e.target.value });
            }}
            className="px-3 py-1.5 rounded-lg border border-slate-300 text-sm bg-white"
          >
            <option value="">All Statuses</option>
            <option value="Draft">Draft</option>
            <option value="Submitted">Submitted</option>
            <option value="Pending Verification">Pending Verification</option>
            <option value="Approved">Approved</option>
            <option value="Rejected">Rejected</option>
          </select>
          <select
            value={filters.category}
            onChange={(e) => {
              setPage(1);
              setFilters({ ...filters, category: e.target.value });
            }}
            className="px-3 py-1.5 rounded-lg border border-slate-300 text-sm bg-white"
          >
            <option value="">All Categories</option>
            {EXPENSE_CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <select
            value={filters.verification_status}
            onChange={(e) => {
              setPage(1);
              setFilters({ ...filters, verification_status: e.target.value });
            }}
            className="px-3 py-1.5 rounded-lg border border-slate-300 text-sm bg-white"
          >
            <option value="">All Verification</option>
            <option value="VERIFIED">Verified</option>
            <option value="NEEDS_VERIFICATION">Needs Verification</option>
          </select>
          <button
            type="button"
            onClick={() => loadClaims(1)}
            className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-xs font-semibold text-slate-700"
          >
            Apply
          </button>
        </div>
      )}

      {/* Claims Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        {loading || semanticLoading ? (
          <div className="p-16 flex justify-center">
            <Loader2 className="w-7 h-7 animate-spin text-blue-600" />
          </div>
        ) : claims.length === 0 ? (
          <div className="p-12 text-center">
            <FileSpreadsheet className="w-10 h-10 text-slate-300 mx-auto mb-3" />
            <p className="text-sm font-medium text-slate-700">No matching claims found</p>
            <p className="text-xs text-slate-500 mt-1">
              Try adjusting your filters or upload a new receipt.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
                <tr>
                  <th className="px-4 py-3">ID</th>
                  <th className="px-4 py-3">Merchant</th>
                  <th className="px-4 py-3">Date</th>
                  <th className="px-4 py-3">Category</th>
                  <th className="px-4 py-3">Amount</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Verification</th>
                  {semanticMode && <th className="px-4 py-3">Match</th>}
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {claims.map(({ claim, similarity_score, match_type }) => (
                  <tr key={claim.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-mono text-xs text-slate-500">#{claim.id}</td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-slate-900">
                        {claim.merchant_name || <span className="text-slate-400 italic">Missing</span>}
                      </p>
                      <p className="text-xs text-slate-500 truncate max-w-xs">
                        {claim.expense_purpose || "No purpose specified"}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-slate-600">{claim.receipt_date || "—"}</td>
                    <td className="px-4 py-3 text-slate-600">{claim.expense_category}</td>
                    <td className="px-4 py-3 font-semibold text-slate-900">
                      {formatCurrency(claim.total_amount, claim.currency)}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge value={claim.claim_status} />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1.5">
                        <StatusBadge value={claim.verification_status} />
                        {claim.unresolved_issues_count > 0 && (
                          <span className="text-[11px] font-semibold text-amber-700">
                            ({claim.unresolved_issues_count})
                          </span>
                        )}
                      </div>
                    </td>
                    {semanticMode && (
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {similarity_score != null ? `${(similarity_score * 100).toFixed(0)}%` : match_type}
                      </td>
                    )}
                    <td className="px-4 py-3 text-right whitespace-nowrap space-x-2">
                      <Link
                        to={`/claims/${claim.id}/review`}
                        className="text-xs font-semibold text-amber-700 hover:text-amber-800"
                      >
                        Edit
                      </Link>
                      <Link
                        to={`/claims/${claim.id}`}
                        className="text-xs font-semibold text-blue-600 hover:text-blue-700"
                      >
                        Details
                      </Link>
                      {claim.claim_status !== "Approved" && (
                        <button
                          onClick={() => handleDeleteClaim(claim.id)}
                          className="text-slate-400 hover:text-rose-600 align-middle"
                          title="Delete claim"
                        >
                          <Trash2 className="w-3.5 h-3.5 inline" />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {!semanticMode && total > 15 && (
          <div className="px-4 py-3 border-t border-slate-200 flex items-center justify-between text-xs text-slate-600">
            <span>
              Page {page} of {Math.ceil(total / 15)} ({total} claims)
            </span>
            <div className="flex gap-2">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="px-3 py-1 rounded border border-slate-300 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                disabled={page * 15 >= total}
                onClick={() => setPage((p) => p + 1)}
                className="px-3 py-1 rounded border border-slate-300 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Manual Claim Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-lg font-bold text-navy-800">Create Manual Claim</h3>
              <button onClick={() => setShowCreateModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreateManualClaim} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Merchant Name</label>
                  <input
                    type="text"
                    value={newClaim.merchant_name}
                    onChange={(e) => setNewClaim({ ...newClaim, merchant_name: e.target.value })}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Receipt Date</label>
                  <input
                    type="date"
                    value={newClaim.receipt_date}
                    onChange={(e) => setNewClaim({ ...newClaim, receipt_date: e.target.value })}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Total Amount</label>
                  <input
                    type="number"
                    step="0.01"
                    value={newClaim.total_amount}
                    onChange={(e) => setNewClaim({ ...newClaim, total_amount: e.target.value })}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Category</label>
                  <select
                    value={newClaim.expense_category}
                    onChange={(e) => setNewClaim({ ...newClaim, expense_category: e.target.value })}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                  >
                    {EXPENSE_CATEGORIES.map((c) => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Expense Purpose</label>
                <input
                  type="text"
                  value={newClaim.expense_purpose}
                  onChange={(e) => setNewClaim({ ...newClaim, expense_purpose: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-sm text-slate-700"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="px-4 py-2 rounded-lg bg-navy-800 text-white text-sm font-semibold disabled:opacity-60"
                >
                  {creating ? "Creating..." : "Create Claim"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
