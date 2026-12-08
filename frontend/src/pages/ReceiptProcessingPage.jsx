import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  FileSearch,
  Loader2,
  RefreshCw,
} from "lucide-react";
import { extractErrorMessage, receiptsAPI } from "../services/api";
import { ReceiptPreview } from "../components/ReceiptPreview";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../context/ToastContext";

export function ReceiptProcessingPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const [receipt, setReceipt] = useState(null);
  const [extractionResult, setExtractionResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [processing, setProcessing] = useState(false);
  const [error, setError] = useState("");

  const loadReceipt = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await receiptsAPI.get(id);
      setReceipt(res.data);
      if (res.data.claim_id) {
        const ext = await receiptsAPI.getExtraction(id);
        setExtractionResult(ext.data);
      }
    } catch (err) {
      setError(extractErrorMessage(err, "Failed to load receipt."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadReceipt();
  }, [id]);

  const runExtraction = async () => {
    setProcessing(true);
    setError("");
    try {
      const res = await receiptsAPI.extract(id);
      setReceipt(res.data.receipt);
      setExtractionResult(res.data);
      if (res.data.warning_message) {
        showToast(res.data.warning_message, "info", 7000);
      } else {
        showToast("OCR & AI extraction completed successfully.", "success");
      }
    } catch (err) {
      const msg = extractErrorMessage(err, "OCR/AI extraction failed.");
      setError(msg);
      showToast(msg, "error");
      loadReceipt();
    } finally {
      setProcessing(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }

  if (!receipt) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-rose-700 text-sm">
        {error || "Receipt not found."}
      </div>
    );
  }

  const claim = extractionResult?.claim;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold text-navy-800">Receipt Processing</h1>
            <span className="text-xs font-mono bg-slate-100 px-2.5 py-1 rounded text-slate-600">
              {receipt.receipt_uid}
            </span>
            <StatusBadge value={receipt.processing_status} />
          </div>
          <p className="text-sm text-slate-500 mt-0.5">{receipt.original_filename}</p>
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={runExtraction}
            disabled={processing}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold shadow-sm disabled:opacity-60"
          >
            {processing ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <RefreshCw className="w-4 h-4" />
            )}
            <span>
              {processing
                ? "Running OCR & Groq AI..."
                : receipt.processing_status === "extracted"
                ? "Re-run OCR & AI"
                : "Start OCR & AI Extraction"}
            </span>
          </button>

          {claim && (
            <button
              onClick={() => navigate(`/claims/${claim.id}/review`)}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-sm font-semibold"
            >
              <span>Review Extracted Claim</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* Pipeline Status Steps */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 flex items-center gap-3">
          <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
          <div>
            <p className="text-sm font-semibold text-slate-900">1. Secure Upload</p>
            <p className="text-xs text-slate-500">Validated &amp; SHA-256 hashed</p>
          </div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4 flex items-center gap-3">
          {processing ? (
            <Loader2 className="w-5 h-5 animate-spin text-blue-600 shrink-0" />
          ) : receipt.ocr_text ? (
            <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
          ) : (
            <FileSearch className="w-5 h-5 text-slate-400 shrink-0" />
          )}
          <div>
            <p className="text-sm font-semibold text-slate-900">2. OCR Text Extraction</p>
            <p className="text-xs text-slate-500">
              {receipt.ocr_confidence
                ? `Confidence: ${(Number(receipt.ocr_confidence) * 100).toFixed(0)}%`
                : "OpenCV + EasyOCR / PyMuPDF"}
            </p>
          </div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4 flex items-center gap-3">
          {processing ? (
            <Loader2 className="w-5 h-5 animate-spin text-blue-600 shrink-0" />
          ) : claim ? (
            <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
          ) : (
            <Cpu className="w-5 h-5 text-slate-400 shrink-0" />
          )}
          <div>
            <p className="text-sm font-semibold text-slate-900">3. Groq AI &amp; Validation</p>
            <p className="text-xs text-slate-500">
              {claim ? `Status: ${claim.verification_status}` : "Structured JSON & Duplicate Check"}
            </p>
          </div>
        </div>
      </div>

      {(error || receipt.error_message) && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 flex items-start gap-3 text-rose-800 text-sm">
          <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
          <div>
            <p className="font-semibold">Processing Issue</p>
            <p className="mt-0.5">{error || receipt.error_message}</p>
          </div>
        </div>
      )}

      {extractionResult?.warning_message && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <strong>Notice:</strong> {extractionResult.warning_message}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="text-base font-semibold text-navy-800 mb-3">Original Receipt Document</h2>
          <ReceiptPreview
            receiptId={receipt.id}
            mimeType={receipt.mime_type}
            filename={receipt.original_filename}
            className="h-[28rem]"
          />
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex flex-col">
          <h2 className="text-base font-semibold text-navy-800 mb-3">
            Extracted OCR Raw Text
          </h2>
          {receipt.ocr_text ? (
            <pre className="flex-1 bg-slate-50 border border-slate-200 rounded-xl p-4 text-xs font-mono text-slate-700 whitespace-pre-wrap overflow-auto max-h-[28rem]">
              {receipt.ocr_text}
            </pre>
          ) : (
            <div className="flex-1 flex flex-col items-center justify-center bg-slate-50 border border-dashed border-slate-300 rounded-xl p-8 text-center">
              <FileSearch className="w-9 h-9 text-slate-300 mb-2" />
              <p className="text-sm font-medium text-slate-600">No OCR text extracted yet</p>
              <p className="text-xs text-slate-400 mt-1">
                Click &quot;Start OCR &amp; AI Extraction&quot; above to process this document.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
