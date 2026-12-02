# MAHIP — Multi-Agent Healthcare Intelligence Platform

A backend-first B.Tech capstone prototype for healthcare workflow support. The system combines:
- FastAPI backend
- Supabase Auth, Postgres and private Storage
- Patient Interaction Agent
- Medical Report Agent
- Medical Knowledge/RAG Agent
- Chest X-ray ML Agent
- Diagnosis Support Agent
- Healthcare Management Agent
- LangGraph-style orchestration
- React/Vite frontend starter
- Evaluation and model-training scaffolding

## Important scope
This repository is a development/research prototype. It is **not a medical device and does not provide definitive diagnosis or treatment**. Use synthetic/de-identified data during development and require professional review of clinical-support outputs.

## Architecture

```text
React/Vite
    |
    v
FastAPI
    |
    +--> Supabase Auth
    +--> Supabase Database
    +--> Supabase Storage
    |
    +--> Agent Orchestrator
           |
           +--> Patient Agent
           +--> Report Agent
           +--> RAG Agent
           +--> Image Agent
           +--> Diagnosis Support Agent
           +--> Management Agent
```

## 1. Supabase
Run `supabase/schema.sql` in the Supabase SQL Editor.

For doctor-managed walk-in patients and consultation history, run the additive
migration `supabase/migrations/20261128_doctor_managed_patients.sql` after the
base schema. It preserves existing patient records and adds explicit
doctor-patient relationships plus independent clinical consultations.
Doctors can create walk-in records through `POST /doctor-patients` or link an
existing registered record through `POST /doctor-patients/link`; both require
an approved doctor profile and are enforced again on every history/consultation
request.

Apply `supabase/migrations/20261202_workflow_analysis.sql` and then
`supabase/migrations/20261203_durable_analysis_jobs.sql` for persisted workflow
results and durable medical analysis processing. The queue migration creates
service-role-only RPCs; authenticated users read job status through the FastAPI
endpoint, which checks patient access. Existing Supabase projects must apply
both migrations before using the new analysis endpoints.

Create private Storage buckets:
- `medical-reports`
- `medical-images`

Enable Email/Password Auth.

For a backend-only trusted service, place the Supabase server secret/service key only in the backend `.env`. Never expose it to React/browser code.

## 2. Backend

Python 3.10+ recommended.

```bash
cd backend
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS/Linux:
# source venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # Windows
# cp .env.example .env   # macOS/Linux
```

Edit `.env`:

```env
SUPABASE_URL=https://YOUR_PROJECT.supabase.co
SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLISHABLE_KEY
SUPABASE_SERVER_KEY=YOUR_SERVER_SECRET_OR_SERVICE_ROLE_KEY
LLM_PROVIDER=gemini
GEMINI_API_KEY=
GEMINI_MODEL=
GEMINI_TIMEOUT_SECONDS=30
GEMINI_ALLOW_MEDICAL_DATA=false
CORS_ORIGINS=http://localhost:5173,https://mahip-frontend.vercel.app
```

`CORS_ORIGINS` is a comma-separated allowlist. Set it in Render to the exact
Vercel deployment origin (and any required preview origin); do not use `*` with
credentials enabled.

The only supported LLM provider is the Gemini Developer API. Set `GEMINI_API_KEY` and `GEMINI_MODEL` from Google AI Studio; model names are not hardcoded. Use a model whose Standard tier is marked free for your project and do not attach billing. Gemini's free tier may use submitted content to improve Google's products. Keep `GEMINI_ALLOW_MEDICAL_DATA=false` until privacy, retention, compliance, and Google data-use terms have been reviewed. With the default false value, clinical agent calls fail closed and return an explicit unavailable status instead of sending medical content. Set it to `true` only after that review. Never put the key in frontend or Vercel variables.

Run:

```bash
uvicorn app.main:app --reload
```

In Render, create a second **Background Worker** service with the same backend
root directory, environment variables, and Python dependencies. Set its start
command to `python -m app.worker`. The web service remains
`uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Queue rows and retry state
live in Supabase Postgres, so Redis is not required. The worker needs network
access to Supabase and the same private storage buckets. A separate Render
worker is an additional billed service; its exact cost depends on the selected
instance and current Render plan. Do not deploy analysis endpoints as the only
worker: they return queued jobs and require the worker to consume them.

Open:
- http://127.0.0.1:8000
- http://127.0.0.1:8000/docs

## 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Set `VITE_API_BASE_URL=http://127.0.0.1:8000` in `frontend/.env` for local development.
For deployment, set it to the public URL of the deployed backend before building the frontend.
On Vercel, configure `VITE_API_BASE_URL=https://mahip.onrender.com` and redeploy
after changing it because Vite embeds environment variables during the build.

### Google sign-in configuration

Set these Vercel environment variables (never set the Google client secret in
the frontend):

```env
VITE_SUPABASE_URL=https://YOUR_PROJECT.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=YOUR_SUPABASE_PUBLISHABLE_KEY
VITE_API_BASE_URL=https://mahip.onrender.com
```

In Google Cloud Console, create a Web OAuth client and add the production
origin `https://mahip-frontend.vercel.app` plus the local development origin
`http://localhost:5173` as authorized JavaScript origins. Add the Supabase
OAuth callback URL shown in Supabase Authentication → URL Configuration as an
authorized redirect URI. In Supabase Authentication → Providers → Google,
enable Google and enter the Google client ID and client secret. Add these
application redirect URLs in Supabase:

```text
https://mahip-frontend.vercel.app/auth/callback
http://localhost:5173/auth/callback
```

The callback restores the Supabase session and calls the backend OAuth
completion endpoint. Existing roles are preserved; new public accounts can
only become patient or pending doctor accounts, never admin accounts.

## 4. RAG

Put approved, non-identifying medical reference documents in:

```text
backend/data/knowledge/
```

Then run:

```bash
python scripts/ingest_knowledge.py
```

The prototype retriever uses TF-IDF + cosine similarity so it can run locally without a vector database. The interface is deliberately isolated so it can later be replaced with Qdrant/Chroma/pgvector.

## 5. Chest X-ray model

The training script uses an ImageFolder-compatible layout:

```text
backend/datasets/chest_xray/
    train/
        class_a/
        class_b/
    val/
        class_a/
        class_b/
    test/
        class_a/
        class_b/
```

Run:

```bash
python scripts/train_xray.py
```

The trained checkpoint is saved under `backend/models/checkpoints/`.

Do not claim clinical diagnostic performance from a small student dataset. Report sensitivity, specificity, precision, recall, F1 and ROC-AUC where appropriate and clearly describe the dataset and split.

## 6. Main API endpoints

- `GET /health`
- `POST /auth/signup`
- `POST /auth/login`
- `GET /patients/{patient_id}`
- `POST /patients`
- `POST /reports/upload`
- `POST /reports/{report_id}/analyze`
- `POST /images/upload`
- `POST /images/{image_id}/analyze`
- `POST /cases`
- `POST /orchestrator/analyze`
- `POST /appointments`
- `GET /agents/logs/{case_id}`

## 7. Development order

1. Supabase schema/auth/storage
2. FastAPI + Supabase connection
3. Patient/doctor CRUD
4. Report upload/extraction
5. Patient agent
6. RAG
7. X-ray model training/evaluation
8. Image agent
9. Diagnosis-support agent
10. Management agent
11. Orchestrator
12. Frontend
13. Testing and evaluation
14. Deployment/documentation

## 8. Security
- Never commit `.env`.
- Never expose the Supabase server secret/service key to the browser.
- Keep medical Storage buckets private.
- Use synthetic/de-identified data for development.
- Add/verify authorization checks before production use.
- Log agent activity without unnecessarily storing sensitive raw content.
