import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  BookOpen,
  Building2,
  Eye,
  FileText,
  Loader2,
  RefreshCw,
  RotateCw,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { extractErrorMessage, policiesAPI } from "../services/api";
import { StatusBadge } from "./StatusBadge";
import { useToast } from "../context/ToastContext";

function formatBytes(bytes) {
  if (!bytes && bytes !== 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function CompanyPoliciesSection({ id = "company-policies" }) {
  const { showToast } = useToast();
  const fileInputRef = useRef(null);
  const replaceInputRef = useRef(null);

  const [policies, setPolicies] = useState([]);
  const [selectedCompanyFilter, setSelectedCompanyFilter] = useState("ALL");
  const [companyInput, setCompanyInput] = useState("");
  const [selectedFile, setSelectedFile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [busyPolicyId, setBusyPolicyId] = useState(null);
  const [replaceTargetId, setReplaceTargetId] = useState(null);

  const loadPolicies = async () => {
    setLoading(true);
    try {
      const res = await policiesAPI.list();
      setPolicies(res.data || []);
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to load company policies."), "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPolicies();
  }, []);

  const companyCounts = useMemo(() => {
    const counts = {};
    for (const p of policies) {
      const comp = p.company_name || "General Organization";
      counts[comp] = (counts[comp] || 0) + 1;
    }
    return Object.entries(counts).sort(([a], [b]) => a.localeCompare(b));
  }, [policies]);

  const visiblePolicies = useMemo(() => {
    if (selectedCompanyFilter === "ALL") return policies;
    return policies.filter(
      (p) => (p.company_name || "General Organization") === selectedCompanyFilter
    );
  }, [policies, selectedCompanyFilter]);

  const handleUpload = async (e) => {
    e.preventDefault();
    if (!selectedFile) {
      showToast("Please select a PDF, DOCX, or TXT policy file first.", "error");
      return;
    }
    setUploading(true);
    try {
      const res = await policiesAPI.upload(selectedFile, companyInput);
      showToast(
        `Policy "${res.data.filename}" (${res.data.company_name || "General"}) indexed (${res.data.chunk_count} chunks).`,
        "success"
      );
      setSelectedFile(null);
      setCompanyInput("");
      if (fileInputRef.current) fileInputRef.current.value = "";
      loadPolicies();
    } catch (err) {
      showToast(extractErrorMessage(err, "Policy upload failed."), "error");
    } finally {
      setUploading(false);
    }
  };

  const handleView = async (policy) => {
    setBusyPolicyId(policy.id);
    try {
      const res = await policiesAPI.getFileBlob(policy.id);
      const url = URL.createObjectURL(res.data);
      window.open(url, "_blank", "noopener,noreferrer");
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (err) {
      showToast(extractErrorMessage(err, "Unable to open policy document."), "error");
    } finally {
      setBusyPolicyId(null);
    }
  };

  const handleReprocess = async (policy) => {
    setBusyPolicyId(policy.id);
    try {
      const res = await policiesAPI.reprocess(policy.id);
      showToast(
        `Reprocessed "${res.data.filename}" (${res.data.page_count} pages, ${res.data.chunk_count} chunks).`,
        "success"
      );
      loadPolicies();
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to reprocess policy document."), "error");
    } finally {
      setBusyPolicyId(null);
    }
  };

  const handleDelete = async (policy) => {
    setBusyPolicyId(policy.id);
    try {
      await policiesAPI.delete(policy.id);
      showToast(`Deleted policy "${policy.filename}".`, "info");
      loadPolicies();
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to delete policy."), "error");
    } finally {
      setBusyPolicyId(null);
    }
  };

  const handleReplaceTrigger = (policyId) => {
    setReplaceTargetId(policyId);
    replaceInputRef.current?.click();
  };

  const handleReplaceFileChange = async (e) => {
    const file = e.target.files?.[0];
    if (!file || !replaceTargetId) return;
    setBusyPolicyId(replaceTargetId);
    try {
      const res = await policiesAPI.replace(replaceTargetId, file);
      showToast(
        `Updated policy "${res.data.filename}" (${res.data.chunk_count} chunks indexed).`,
        "success"
      );
      loadPolicies();
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to update policy document."), "error");
    } finally {
      setBusyPolicyId(null);
      setReplaceTargetId(null);
      if (replaceInputRef.current) replaceInputRef.current.value = "";
    }
  };

  return (
    <section
      id={id}
      className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden"
    >
      <div className="px-5 py-4 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-blue-50 border border-blue-200 flex items-center justify-center shrink-0 mt-0.5">
            <BookOpen className="w-4 h-4 text-blue-600" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-navy-800">Company Policies</h2>
            <p className="text-xs text-slate-500">
              Company-wise policy knowledge base (PDF, DOCX, TXT). Digital and scanned PDFs are automatically extracted, classified, and indexed for RAG verification.
            </p>
          </div>
        </div>
        <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-700 border border-slate-200 shrink-0">
          {policies.length} Document{policies.length === 1 ? "" : "s"}
        </span>
      </div>

      {/* Company-wise Filter Strip */}
      {companyCounts.length > 0 && (
        <div className="px-5 py-3 bg-white border-b border-slate-200 flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-slate-500 mr-1 flex items-center gap-1">
            <Building2 className="w-3.5 h-3.5" />
            <span>Companies:</span>
          </span>
          <button
            type="button"
            onClick={() => setSelectedCompanyFilter("ALL")}
            className={`px-3 py-1 rounded-full text-xs font-semibold border transition-colors ${
              selectedCompanyFilter === "ALL"
                ? "bg-navy-800 text-white border-navy-800"
                : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100"
            }`}
          >
            All ({policies.length})
          </button>
          {companyCounts.map(([comp, count]) => (
            <button
              key={comp}
              type="button"
              onClick={() => setSelectedCompanyFilter(comp)}
              className={`px-3 py-1 rounded-full text-xs font-semibold border transition-colors ${
                selectedCompanyFilter === comp
                  ? "bg-blue-600 text-white border-blue-600"
                  : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100"
              }`}
            >
              {comp} ({count})
            </button>
          ))}
        </div>
      )}

      {/* Upload Bar */}
      <form
        onSubmit={handleUpload}
        className="px-5 py-4 bg-slate-50/70 border-b border-slate-200 flex flex-col lg:flex-row lg:items-center justify-between gap-3"
      >
        <div className="flex-1 flex flex-col sm:flex-row sm:items-center gap-2.5">
          <label className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium text-slate-700 cursor-pointer">
            <UploadCloud className="w-4 h-4 text-blue-600" />
            <span className="truncate max-w-xs">
              {selectedFile ? selectedFile.name : "Choose Policy File (PDF, DOCX, TXT)"}
            </span>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.docx,.txt"
              onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
              className="hidden"
            />
          </label>
          <input
            type="text"
            value={companyInput}
            onChange={(e) => setCompanyInput(e.target.value)}
            placeholder="Company (auto-detect)"
            aria-label="Company name"
            className="px-3 py-2 rounded-lg border border-slate-300 bg-white text-sm text-slate-800 placeholder:text-slate-400 sm:w-52 focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          {selectedFile && (
            <span className="text-xs text-slate-500 shrink-0">
              {formatBytes(selectedFile.size)}
            </span>
          )}
        </div>

        <button
          type="submit"
          disabled={uploading || !selectedFile}
          className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-navy-800 hover:bg-navy-900 text-white text-sm font-semibold disabled:opacity-50 shrink-0"
        >
          {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <UploadCloud className="w-4 h-4" />}
          <span>{uploading ? "Processing & Indexing..." : "Upload & Index Policy"}</span>
        </button>
      </form>

      <input
        ref={replaceInputRef}
        type="file"
        accept=".pdf,.docx,.txt"
        onChange={handleReplaceFileChange}
        className="hidden"
      />

      {/* Uploaded Policies Table */}
      <div className="overflow-x-auto">
        {loading ? (
          <div className="py-10 flex justify-center">
            <Loader2 className="w-6 h-6 animate-spin text-blue-600" />
          </div>
        ) : (
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
              <tr>
                <th className="px-4 py-3">Company &amp; Policy Subject</th>
                <th className="px-4 py-3">Document</th>
                <th className="px-4 py-3">Pages / Chunks</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {visiblePolicies.map((p) => (
                <tr key={p.id} className="hover:bg-slate-50/70 align-top">
                  <td className="px-4 py-3 max-w-[260px]">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold bg-blue-50 text-blue-800 border border-blue-200">
                        {p.company_name || "General Organization"}
                      </span>
                      {p.policy_category && (
                        <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-medium bg-slate-100 text-slate-700 border border-slate-200">
                          {p.policy_category}
                        </span>
                      )}
                    </div>
                    <p className="text-xs font-semibold text-slate-900 mt-1 break-words">
                      {p.policy_title || p.filename}
                    </p>
                    {p.scope_note && (
                      <p className="text-[11px] text-slate-500 mt-0.5 line-clamp-2" title={p.scope_note}>
                        {p.scope_note}
                      </p>
                    )}
                  </td>
                  <td className="px-4 py-3 max-w-[230px]">
                    <div className="flex items-start gap-2 min-w-0">
                      <FileText className="w-4 h-4 text-blue-600 shrink-0 mt-0.5" />
                      <div className="min-w-0">
                        <p className="font-medium text-slate-900 break-all text-xs sm:text-sm">
                          {p.filename}
                        </p>
                        <p className="text-[11px] text-slate-500 uppercase mt-0.5">
                          {p.file_format} • {formatBytes(p.file_size)}
                          {p.extraction_method ? ` • ${p.extraction_method.replace(/_/g, " ")}` : ""}
                        </p>
                        <p className="text-[11px] text-slate-400 mt-0.5">
                          Uploaded {new Date(p.upload_date).toLocaleDateString()}
                        </p>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-slate-700 whitespace-nowrap text-xs">
                    {p.page_count} page{p.page_count === 1 ? "" : "s"}
                    <span className="block text-slate-500">
                      {p.chunk_count} chunk{p.chunk_count === 1 ? "" : "s"}
                    </span>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <StatusBadge value={p.processing_status} />
                    {p.error_message && (
                      <p className="text-xs text-rose-600 mt-1 max-w-[160px] break-words">{p.error_message}</p>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex flex-wrap justify-end gap-1.5 max-w-[200px]">
                      <button
                        type="button"
                        disabled={busyPolicyId === p.id}
                        onClick={() => handleView(p)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-50"
                        title="View policy document"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        <span>View</span>
                      </button>
                      <button
                        type="button"
                        disabled={busyPolicyId === p.id}
                        onClick={() => handleReprocess(p)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-xs font-medium text-blue-800 disabled:opacity-50"
                        title="Re-extract, re-classify, and re-index this policy"
                      >
                        <RotateCw className="w-3.5 h-3.5" />
                        <span>Reprocess</span>
                      </button>
                      <button
                        type="button"
                        disabled={busyPolicyId === p.id}
                        onClick={() => handleReplaceTrigger(p.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-50"
                        title="Upload updated version of this policy"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                        <span>Update</span>
                      </button>
                      <button
                        type="button"
                        disabled={busyPolicyId === p.id}
                        onClick={() => handleDelete(p)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-rose-200 bg-rose-50 hover:bg-rose-100 text-xs font-semibold text-rose-700 disabled:opacity-50"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        <span>Delete</span>
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {visiblePolicies.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-slate-500">
                    No company policy documents found for this filter. Upload a PDF, DOCX, or TXT policy above to enable RAG compliance checks.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
