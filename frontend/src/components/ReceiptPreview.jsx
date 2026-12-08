import React, { useEffect, useState } from "react";
import { FileText, Loader2 } from "lucide-react";
import { receiptsAPI } from "../services/api";

export function ReceiptPreview({ receiptId, mimeType, filename, className = "h-96" }) {
  const [blobUrl, setBlobUrl] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!receiptId) {
      setLoading(false);
      return;
    }
    let objectUrl = null;
    setLoading(true);
    setError("");
    receiptsAPI
      .getFileBlob(receiptId)
      .then((res) => {
        objectUrl = URL.createObjectURL(res.data);
        setBlobUrl(objectUrl);
      })
      .catch(() => setError("Unable to load receipt preview."))
      .finally(() => setLoading(false));

    return () => {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [receiptId]);

  if (!receiptId) {
    return (
      <div className={`flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50 text-slate-400 ${className}`}>
        <FileText className="w-8 h-8 mb-2" />
        <span className="text-sm">No receipt document attached</span>
      </div>
    );
  }

  if (loading) {
    return (
      <div className={`flex items-center justify-center rounded-xl border border-slate-200 bg-slate-50 ${className}`}>
        <Loader2 className="w-6 h-6 animate-spin text-blue-600" />
      </div>
    );
  }

  if (error || !blobUrl) {
    return (
      <div className={`flex items-center justify-center rounded-xl border border-rose-200 bg-rose-50 text-rose-700 text-sm ${className}`}>
        {error || "Preview unavailable"}
      </div>
    );
  }

  const isPdf = mimeType === "application/pdf" || filename?.toLowerCase().endsWith(".pdf");

  if (isPdf) {
    return (
      <iframe
        src={blobUrl}
        title={filename || "Receipt PDF"}
        className={`w-full rounded-xl border border-slate-200 bg-white ${className}`}
      />
    );
  }

  return (
    <div className={`overflow-auto rounded-xl border border-slate-200 bg-slate-100 flex items-center justify-center p-2 ${className}`}>
      <img
        src={blobUrl}
        alt={filename || "Receipt preview"}
        className="max-h-full max-w-full object-contain rounded-lg shadow-sm"
      />
    </div>
  );
}
