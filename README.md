# Receipt and Claim Extractor (ClaimFlow AI)

An AI-powered full-stack expense intelligence and reimbursement verification platform built with **React, Vite, Tailwind CSS, FastAPI, SQLAlchemy, SQLite, OpenCV, EasyOCR, PyMuPDF, Groq Cloud API, Hugging Face Sentence-Transformers, ChromaDB, and FAISS**.

## End-to-End Workflow

`UPLOAD RECEIPT -> OCR EXTRACTION -> AI INFORMATION EXTRACTION (GROQ) -> VALIDATION & MISSING-FIELD DETECTION -> DUPLICATE DETECTION -> MANUAL VERIFICATION -> CLAIM SUBMISSION -> ADMIN APPROVAL -> CSV/PDF REPORT GENERATION`

---

## Core Modules

1. **Authentication & RBAC (`Employee` & `Admin`)**
   - Bcrypt password hashing, JWT bearer tokens, protected routes, user isolation, and admin role management.
2. **Secure Receipt Upload**
   - Drag-and-drop multi-file upload (`.jpg`, `.jpeg`, `.png`, `.pdf`, up to 10 MB), extension + magic-byte validation, SHA-256 deduplication hash, UUID server filenames, unique `REC-*` receipt IDs, and authenticated blob previews.
3. **OCR & Document Processing**
   - Image preprocessing with Pillow + OpenCV (upscaling, sharpening, denoising, CLAHE contrast enhancement, deskewing) + EasyOCR.
   - PDF processing with PyMuPDF (`fitz`) for selectable text and high-DPI page rendering + EasyOCR for scanned PDFs.
4. **Groq Cloud AI Extraction**
   - Configurable `GROQ_MODEL` (default `llama-3.3-70b-versatile`) with `response_format={"type": "json_object"}`.
   - Extracts merchant name, receipt number, date, total amount, currency, tax amount, expense purpose, category, payment method, and line items.
   - Never invents missing fields (`null` when unavailable), distinguishes explicit vs AI-inferred expense purpose, and preserves raw OCR text.
   - Explicit **Demo Fallback Mode** when `GROQ_API_KEY` is not set (clearly labelled in API responses and UI).
5. **Missing Information & Conflict Detection**
   - Flags missing merchant/date/amount/purpose, invalid date formats, non-positive amounts, tax exceeding total, line-item sum mismatches, low OCR confidence, and unconfirmed AI-inferred purposes.
6. **Expense Categorization**
   - `Food and Dining`, `Transportation`, `Accommodation`, `Office Supplies`, `Medical`, `Travel`, `Entertainment`, `Other`.
7. **Duplicate Receipt Detection**
   - File hash comparison, receipt number matching, merchant+date+amount matching, and ChromaDB/FAISS semantic similarity. Flags duplicates for verification without auto-rejecting.
8. **AI-Powered Semantic Search**
   - Combines Hugging Face `all-MiniLM-L6-v2` embeddings + ChromaDB (or optional FAISS) with SQL numeric/date/category filter parsing (e.g., *"Find receipts above ₹1,000"*, *"Find transportation expenses from December"*).
9. **Claim Management & Audit Trail**
   - Full lifecycle (`Draft`, `Submitted`, `Pending Verification`, `Approved`, `Rejected`), verification comments, and immutable `claim_history`.
10. **Analytics Dashboard & Exports**
    - Interactive charts (Monthly Expenses, Category Distribution, Claim Status Distribution, Monthly Claim Trends), CSV export, PDF report export (ReportLab), and print-ready claim summaries.

---

## Folder Structure

```text
receipt-claim-extractor/
├── frontend/                  # React + Vite + Tailwind CSS
│   ├── src/
│   │   ├── components/
│   │   ├── context/
│   │   ├── layouts/
│   │   ├── pages/
│   │   └── services/
│   ├── vercel.json
│   └── .env.example
├── backend/                   # Python + FastAPI + SQLAlchemy + AI/OCR
│   ├── app/
│   │   ├── api/
│   │   ├── ai/
│   │   ├── database/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── utils/
│   │   ├── config.py
│   │   └── main.py
│   ├── samples/               # Sample receipt generator (PNG, JPG, PDF)
│   ├── tests/                 # Pytest suite
│   ├── gunicorn.conf.py
│   ├── requirements.txt
│   └── .env.example
├── deployment/                # Docker, Docker Compose, and Render configs
└── README.md
```

---

## Obtaining & Configuring a Groq API Key

1. Sign in at [Groq Console](https://console.groq.com/keys) and generate an API key.
2. Copy `backend/.env.example` to `backend/.env`.
3. Set:
   ```env
   GROQ_API_KEY=gsk_your_actual_key_here
   GROQ_MODEL=llama-3.3-70b-versatile
   SECRET_KEY=replace-with-a-long-random-secret
   ```
   > If `GROQ_API_KEY` is left blank and `ENABLE_DEMO_AI_FALLBACK=true`, the backend parses your actual OCR text with a local heuristic parser and explicitly marks every resulting claim as **Demo Extraction Mode**.

---

## Local Development Setup

### 1. Backend (FastAPI + Uvicorn)

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Generate sample receipt images and PDFs:
```bash
python samples/generate_samples.py
```

Run automated tests:
```bash
pytest -v
```

### 2. Frontend (React + Vite + Tailwind)

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open `http://localhost:5173`.

### Demo Accounts (seeded automatically on empty database)
- **Employee:** `employee@claimflow.com` / `Employee@123`
- **Admin:** `admin@claimflow.com` / `Admin@123`

---

## Production Deployment

### Important Persistent Storage Requirement
SQLite (`receipts.db`), uploaded receipt files (`uploads/`), generated PDF reports (`generated_reports/`), and vector stores (`chroma_db/`, `faiss_index/`) **require persistent disk storage**. Do not deploy on ephemeral filesystems without mounting a persistent volume.

### Backend (Gunicorn + Uvicorn Workers)
Use the included `deployment/Dockerfile.backend`, `deployment/docker-compose.yml`, or `deployment/render.yaml` (which mounts a persistent disk at `/var/data` or `/data`):
```bash
gunicorn -c gunicorn.conf.py app.main:app
```

### Frontend (Vercel)
1. Import the `frontend/` directory into Vercel.
2. Set environment variable `VITE_API_BASE_URL` to your deployed backend URL (e.g., `https://api.yourdomain.com`).
3. Set `FRONTEND_URL` on the backend to your Vercel URL (e.g., `https://your-app.vercel.app`) for CORS.
4. `frontend/vercel.json` handles SPA client-side routing rewrites automatically.
