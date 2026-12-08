import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BookOpen, Check, Loader2, Search, ShieldCheck, Users, X } from "lucide-react";
import { adminAPI, extractErrorMessage } from "../services/api";
import { formatCurrency, StatusBadge } from "../components/StatusBadge";
import { CompanyPoliciesSection } from "../components/CompanyPoliciesSection";
import { useToast } from "../context/ToastContext";

export function AdminPage() {
  const { showToast } = useToast();
  const [dashboard, setDashboard] = useState(null);
  const [claims, setClaims] = useState([]);
  const [totalClaimsCount, setTotalClaimsCount] = useState(0);
  const [users, setUsers] = useState([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [activeSearch, setActiveSearch] = useState("");
  const [commentMap, setCommentMap] = useState({});
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);

  const loadAll = async (searchOverride = activeSearch) => {
    setLoading(true);
    try {
      const [dashRes, claimsRes, usersRes] = await Promise.all([
        adminAPI.dashboard(),
        adminAPI.listClaims({
          claim_status: statusFilter || undefined,
          search: searchOverride.trim() || undefined,
          page_size: 50,
        }),
        adminAPI.listUsers(),
      ]);
      setDashboard(dashRes.data);
      setClaims(claimsRes.data.items || []);
      setTotalClaimsCount(claimsRes.data.total ?? (claimsRes.data.items || []).length);
      setUsers(usersRes.data || []);
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to load admin console."), "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      setActiveSearch(searchInput);
    }, 250);
    return () => clearTimeout(timer);
  }, [searchInput]);

  useEffect(() => {
    loadAll(activeSearch);
  }, [statusFilter, activeSearch]);

  const handleDecision = async (claimId, action) => {
    setBusyId(claimId);
    try {
      const comment = commentMap[claimId] || "";
      if (action === "approve") {
        await adminAPI.approveClaim(claimId, comment);
        showToast(`Claim #${claimId} approved.`, "success");
      } else {
        await adminAPI.rejectClaim(claimId, comment);
        showToast(`Claim #${claimId} rejected.`, "info");
      }
      loadAll(activeSearch);
    } catch (err) {
      showToast(extractErrorMessage(err, "Decision failed."), "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleRoleToggle = async (u) => {
    const newRole = u.role === "admin" ? "employee" : "admin";
    try {
      await adminAPI.updateUserRole(u.id, newRole);
      showToast(`Updated ${u.name}'s role to ${newRole}.`, "success");
      loadAll(activeSearch);
    } catch (err) {
      showToast(extractErrorMessage(err, "Role update failed."), "error");
    }
  };

  if (loading && !dashboard) {
    return (
      <div className="py-24 flex justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-6 h-6 text-blue-600" />
            <h1 className="text-2xl font-bold text-navy-800">Admin Management</h1>
          </div>
          <p className="text-sm text-slate-500 mt-0.5">
            Review organization-wide claims, approve or reject reimbursements, and manage user roles.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            to="/admin/policies"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium text-navy-800"
          >
            <BookOpen className="w-4 h-4 text-blue-600" />
            <span>Company Policies</span>
          </Link>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3.5 py-2 rounded-lg border border-slate-300 text-sm bg-white"
          >
            <option value="">All Claim Statuses</option>
            <option value="Submitted">Submitted</option>
            <option value="Pending Verification">Pending Verification</option>
            <option value="Approved">Approved</option>
            <option value="Rejected">Rejected</option>
            <option value="Draft">Draft</option>
          </select>
        </div>
      </div>

      {/* Admin KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Total Users</p>
          <p className="text-xl font-bold text-navy-800 mt-1">{dashboard?.total_users ?? 0}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Total Claims</p>
          <p className="text-xl font-bold text-slate-900 mt-1">{dashboard?.total_claims ?? 0}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Pending Verification</p>
          <p className="text-xl font-bold text-amber-700 mt-1">{dashboard?.pending_verification ?? 0}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Approved</p>
          <p className="text-xl font-bold text-emerald-700 mt-1">{dashboard?.approved_claims ?? 0}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-500">Total Amount</p>
          <p className="text-xl font-bold text-navy-800 mt-1">
            {formatCurrency(dashboard?.total_expense_amount ?? 0, "INR")}
          </p>
        </div>
      </div>

      {/* Claims Approval Queue */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-navy-800">Claims Review Queue</h2>
            <p className="text-xs text-slate-500">
              Showing {claims.length} of {totalClaimsCount} matching claim{totalClaimsCount === 1 ? "" : "s"}
            </p>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              setActiveSearch(searchInput);
            }}
            className="relative w-full md:w-96"
          >
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-2.5" />
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search employee, email, merchant, receipt #, or #ID..."
              aria-label="Search employee claims"
              className="w-full pl-9 pr-9 py-2 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
            {searchInput && (
              <button
                type="button"
                onClick={() => {
                  setSearchInput("");
                  setActiveSearch("");
                }}
                className="absolute right-2.5 top-2 text-slate-400 hover:text-slate-600 p-0.5"
                aria-label="Clear claim search"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </form>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
              <tr>
                <th className="px-4 py-3">Claim</th>
                <th className="px-4 py-3">Employee</th>
                <th className="px-4 py-3">Amount</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Verification</th>
                <th className="px-4 py-3">Admin Comment</th>
                <th className="px-4 py-3 text-right">Decision</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {claims.map((c) => (
                <tr key={c.id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3">
                    <Link to={`/claims/${c.id}`} className="font-semibold text-blue-600 hover:underline">
                      #{c.id} • {c.merchant_name || "Unknown"}
                    </Link>
                    <p className="text-xs text-slate-500">{c.receipt_date || "No date"} • {c.expense_category}</p>
                  </td>
                  <td className="px-4 py-3">
                    <p className="text-slate-800 font-medium">{c.user_name || "—"}</p>
                    {c.user_email && <p className="text-xs text-slate-500">{c.user_email}</p>}
                  </td>
                  <td className="px-4 py-3 font-semibold text-slate-900">
                    {formatCurrency(c.total_amount, c.currency)}
                  </td>
                  <td className="px-4 py-3"><StatusBadge value={c.claim_status} /></td>
                  <td className="px-4 py-3"><StatusBadge value={c.verification_status} /></td>
                  <td className="px-4 py-3">
                    <input
                      type="text"
                      value={commentMap[c.id] || ""}
                      onChange={(e) => setCommentMap({ ...commentMap, [c.id]: e.target.value })}
                      placeholder="Optional note..."
                      className="px-2.5 py-1 rounded border border-slate-300 text-xs w-44"
                    />
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                    <Link
                      to={`/claims/${c.id}`}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-semibold"
                    >
                      Policy Review
                    </Link>
                    <button
                      disabled={busyId === c.id}
                      onClick={() => handleDecision(c.id, "approve")}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50"
                    >
                      <Check className="w-3.5 h-3.5" />
                      Approve
                    </button>
                    <button
                      disabled={busyId === c.id}
                      onClick={() => handleDecision(c.id, "reject")}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold disabled:opacity-50"
                    >
                      <X className="w-3.5 h-3.5" />
                      Reject
                    </button>
                  </td>
                </tr>
              ))}
              {claims.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                    No claims found matching your search or filter.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Company Policies Section */}
      <CompanyPoliciesSection />

      {/* User Role Management */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center gap-2">
          <Users className="w-4 h-4 text-navy-700" />
          <h2 className="text-base font-semibold text-navy-800">Users &amp; Roles</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
              <tr>
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Email</th>
                <th className="px-4 py-3">Department</th>
                <th className="px-4 py-3">Role</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="px-4 py-3 font-medium text-slate-900">{u.name}</td>
                  <td className="px-4 py-3 text-slate-600">{u.email}</td>
                  <td className="px-4 py-3 text-slate-600">{u.department || "—"}</td>
                  <td className="px-4 py-3 uppercase text-xs font-semibold">{u.role}</td>
                  <td className="px-4 py-3 text-right">
                    <button
                      onClick={() => handleRoleToggle(u)}
                      className="px-3 py-1 rounded-lg border border-slate-300 hover:bg-slate-50 text-xs font-medium text-slate-700"
                    >
                      Make {u.role === "admin" ? "Employee" : "Admin"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
