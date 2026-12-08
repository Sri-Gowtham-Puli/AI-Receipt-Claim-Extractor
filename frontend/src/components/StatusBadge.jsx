import React from "react";

const STATUS_STYLES = {
  Draft: "bg-slate-100 text-slate-700 border-slate-200",
  Submitted: "bg-blue-50 text-blue-700 border-blue-200",
  "Pending Verification": "bg-amber-50 text-amber-800 border-amber-200",
  Approved: "bg-emerald-50 text-emerald-700 border-emerald-200",
  Rejected: "bg-rose-50 text-rose-700 border-rose-200",
  VERIFIED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  NEEDS_VERIFICATION: "bg-amber-50 text-amber-800 border-amber-200",
  high: "bg-rose-50 text-rose-700 border-rose-200",
  medium: "bg-amber-50 text-amber-800 border-amber-200",
  low: "bg-blue-50 text-blue-700 border-blue-200",
  extracted: "bg-emerald-50 text-emerald-700 border-emerald-200",
  uploaded: "bg-slate-100 text-slate-700 border-slate-200",
  processing: "bg-blue-50 text-blue-700 border-blue-200",
  failed: "bg-rose-50 text-rose-700 border-rose-200",
  indexed: "bg-emerald-50 text-emerald-700 border-emerald-200",
  "Recommended for Approval": "bg-emerald-50 text-emerald-700 border-emerald-200",
  "Recommended for Rejection": "bg-rose-50 text-rose-700 border-rose-200",
  "Requires Clarification": "bg-amber-50 text-amber-800 border-amber-200",
  "Requires Special Approval": "bg-violet-50 text-violet-700 border-violet-200",
  "Insufficient Policy Information": "bg-slate-100 text-slate-700 border-slate-300",
};

export function StatusBadge({ value, label }) {
  const cls = STATUS_STYLES[value] || "bg-slate-100 text-slate-700 border-slate-200";
  const text = label || String(value || "").replace(/_/g, " ");
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border ${cls}`}
    >
      {text}
    </span>
  );
}

export const EXPENSE_CATEGORIES = [
  "Food and Dining",
  "Transportation",
  "Accommodation",
  "Office Supplies",
  "Medical",
  "Travel",
  "Entertainment",
  "Other",
];

export function formatCurrency(amount, currency = "INR") {
  if (amount === null || amount === undefined || amount === "") return "—";
  const num = Number(amount);
  if (Number.isNaN(num)) return String(amount);
  try {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: currency || "INR",
      maximumFractionDigits: 2,
    }).format(num);
  } catch {
    return `${currency || "INR"} ${num.toFixed(2)}`;
  }
}
