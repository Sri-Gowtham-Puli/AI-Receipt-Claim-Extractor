import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  FileImage,
  FileText,
  Loader2,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { extractErrorMessage, receiptsAPI } from "../services/api";
import { useToast } from "../context/ToastContext";
import { StatusBadge } from "../components/StatusBadge";
import receiptScanningImg from "../assets/illustrations/receipt-scanning.webp";

const ALLOWED_EXTS = [".jpg", ".jpeg", ".png", ".pdf"];
const MAX_SIZE_BYTES = 10 * 1024 * 1024;

export function UploadReceiptPage() {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const inputRef = useRef(null);

  const [selectedFiles, setSelectedFiles] = useState([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [uploadedReceipts, setUploadedReceipts] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [error, setError] = useState("");

  const fetchReceipts = () => {
    setHistoryLoading(true);
    receiptsAPI
      .list()
      .then((res) => setUploadedReceipts(res.data || []))
      .catch(() => {})
      .finally(() => setHistoryLoading(false));
  };

  useEffect(() => {
    fetchReceipts();
  }, []);

  const validateAndAddFiles = (fileList) => {
    setError("");
    const incoming = Array.from(fileList || []);
    const valid = [];
    const errors = [];

    incoming.forEach((file) => {
      const nameLower = file.name.toLowerCase();
      const hasValidExt = ALLOWED_EXTS.some((ext) => nameLower.endsWith(ext));
      if (!hasValidExt) {
        errors.push(`${file.name}: unsupported format (use JPG, JPEG, PNG, or PDF).`);
        return;
      }
      if (file.size === 0) {
        errors.push(`${file.name}: file is empty.`);
        return;
      }
      if (file.size > MAX_SIZE_BYTES) {
        errors.push(`${file.name}: exceeds 10 MB limit.`);
        return;
      }
      const previewUrl = file.type.startsWith("image/") ? URL.createObjectURL(file) : null;
      valid.push({ file, previewUrl, id: `${file.name}-${file.size}-${Date.now()}` });
    });

    if (errors.length) setError(errors.join(" "));
    if (valid.length) setSelectedFiles((prev) => [...prev, ...valid]);
  };

  const removeSelected = (id) => {
    setSelectedFiles((prev) => {
      const target = prev.find((p) => p.id === id);
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((p) => p.id !== id);
    });
  };

  const handleUpload = async () => {
    if (!selectedFiles.length) return;
    setUploading(true);
    setProgress(0);
    setError("");

    try {
      const res = await receiptsAPI.upload(
        selectedFiles.map((s) => s.file),
        (evt) => {
          if (evt.total) {
            setProgress(Math.round((evt.loaded * 100) / evt.total));
          }
        }
      );
      const created = res.data || [];
      showToast(`Uploaded ${created.length} receipt(s) securely.`, "success");
      selectedFiles.forEach((s) => s.previewUrl && URL.revokeObjectURL(s.previewUrl));
      setSelectedFiles([]);
      fetchReceipts();
      if (created.length === 1) {
        navigate(`/receipts/${created[0].id}/process`);
      }
    } catch (err) {
      setError(extractErrorMessage(err, "Upload failed."));
    } finally {
      setUploading(false);
    }
  };

  const handleDeleteReceipt = async (id) => {
    try {
      await receiptsAPI.delete(id);
      showToast("Receipt deleted.", "info");
      setUploadedReceipts((prev) => prev.filter((r) => r.id !== id));
    } catch (err) {
      showToast(extractErrorMessage(err, "Could not delete receipt."), "error");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
        <div>
          <h1 className="text-2xl font-bold text-navy-800">Upload Receipts &amp; Invoices</h1>
          <p className="text-sm text-slate-500 mt-1">
            Upload one or multiple JPG, PNG, or PDF receipts (max 10 MB each) for automated scanning and AI extraction.
          </p>
        </div>
        <img
          src={receiptScanningImg}
          alt="Smart receipt scanning illustration"
          className="w-28 h-20 object-contain rounded-lg border border-slate-100 bg-slate-50 p-1 shrink-0 hidden sm:block"
        />
      </div>

      {/* Dropzone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          validateAndAddFiles(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`cursor-pointer rounded-2xl border-2 border-dashed p-10 text-center transition-colors bg-white ${
          dragging
            ? "border-blue-600 bg-blue-50/50"
            : "border-slate-300 hover:border-blue-500 hover:bg-slate-50/70"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".jpg,.jpeg,.png,.pdf"
          className="hidden"
          onChange={(e) => {
            validateAndAddFiles(e.target.files);
            e.target.value = "";
          }}
        />
        <div className="w-14 h-14 rounded-2xl bg-blue-50 text-blue-600 flex items-center justify-center mx-auto mb-4">
          <UploadCloud className="w-7 h-7" />
        </div>
        <p className="text-base font-semibold text-slate-800">
          Drag and drop receipts here, or <span className="text-blue-600">browse files</span>
        </p>
        <p className="text-xs text-slate-500 mt-1.5">
          Supports JPG, JPEG, PNG, and PDF • Up to 10 MB per file • Multiple selection enabled
        </p>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {/* Queued Files Preview */}
      {selectedFiles.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-navy-800">
              Ready to Upload ({selectedFiles.length} file{selectedFiles.length > 1 ? "s" : ""})
            </h2>
            <button
              onClick={handleUpload}
              disabled={uploading}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold disabled:opacity-60"
            >
              {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <UploadCloud className="w-4 h-4" />}
              <span>{uploading ? `Uploading ${progress}%...` : "Upload All"}</span>
            </button>
          </div>

          {uploading && (
            <div className="w-full bg-slate-100 rounded-full h-2 overflow-hidden">
              <div
                className="bg-blue-600 h-2 transition-all duration-200"
                style={{ width: `${progress}%` }}
              />
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {selectedFiles.map((item) => (
              <div
                key={item.id}
                className="flex items-center gap-3 p-3 rounded-xl border border-slate-200 bg-slate-50"
              >
                {item.previewUrl ? (
                  <img
                    src={item.previewUrl}
                    alt={item.file.name}
                    className="w-12 h-12 rounded-lg object-cover border border-slate-200 shrink-0"
                  />
                ) : (
                  <div className="w-12 h-12 rounded-lg bg-rose-50 text-rose-600 flex items-center justify-center shrink-0">
                    <FileText className="w-6 h-6" />
                  </div>
                )}
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-slate-800 truncate">{item.file.name}</p>
                  <p className="text-xs text-slate-500">
                    {(item.file.size / 1024).toFixed(1)} KB
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => removeSelected(item.id)}
                  className="text-slate-400 hover:text-rose-600 p-1"
                  aria-label="Remove file"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Uploaded Receipts Library */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h2 className="text-base font-semibold text-navy-800">Uploaded Receipt Documents</h2>
          <span className="text-xs text-slate-500">{uploadedReceipts.length} total</span>
        </div>

        {historyLoading ? (
          <div className="p-10 flex justify-center">
            <Loader2 className="w-6 h-6 animate-spin text-blue-600" />
          </div>
        ) : uploadedReceipts.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No receipts uploaded yet. Drop a file above to get started.
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {uploadedReceipts.map((rec) => (
              <div
                key={rec.id}
                className="px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50/70"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-lg bg-navy-50 text-navy-700 flex items-center justify-center shrink-0">
                    {rec.mime_type === "application/pdf" ? (
                      <FileText className="w-5 h-5" />
                    ) : (
                      <FileImage className="w-5 h-5" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <p className="text-sm font-semibold text-slate-900 truncate">
                        {rec.original_filename}
                      </p>
                      <span className="text-[11px] font-mono bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                        {rec.receipt_uid}
                      </span>
                      <StatusBadge value={rec.processing_status} />
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {(rec.file_size / 1024).toFixed(1)} KB • Uploaded{" "}
                      {new Date(rec.created_at).toLocaleString()}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {rec.claim_id ? (
                    <button
                      onClick={() => navigate(`/claims/${rec.claim_id}/review`)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-emerald-200 bg-emerald-50 text-emerald-700 text-xs font-semibold hover:bg-emerald-100"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      Review Claim #{rec.claim_id}
                    </button>
                  ) : null}
                  <button
                    onClick={() => navigate(`/receipts/${rec.id}/process`)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-xs font-semibold"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    {rec.processing_status === "extracted" ? "Re-run OCR & AI" : "Extract with AI"}
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => handleDeleteReceipt(rec.id)}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                    title="Delete receipt"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
