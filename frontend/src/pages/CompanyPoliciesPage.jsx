import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, BookOpen } from "lucide-react";
import { CompanyPoliciesSection } from "../components/CompanyPoliciesSection";

export function CompanyPoliciesPage() {
  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <BookOpen className="w-6 h-6 text-blue-600" />
            <h1 className="text-2xl font-bold text-navy-800">Company Policies</h1>
          </div>
          <p className="text-sm text-slate-500 mt-0.5">
            Manage authoritative expense reimbursement policy documents indexed for AI compliance verification.
          </p>
        </div>

        <Link
          to="/admin"
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium text-slate-700"
        >
          <ArrowLeft className="w-4 h-4" />
          <span>Back to Admin Management</span>
        </Link>
      </div>

      <CompanyPoliciesSection />
    </div>
  );
}
