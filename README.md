# Chaukanna — A Flight Simulator for Fraud

Chaukanna is a voice-and-message scam-awareness training platform built for Indian users. Users check suspicious messages in **Scam Detective**, automatically turn those manipulation techniques into a safe fictional voice call (**Scam-to-Simulation**), practise resisting live pressure in **Scam Simulator**, receive evidence-backed **AI Referee** feedback, and track recurring weaknesses in **My Progress**.

## Features Implemented

1. **AI Scam Simulator (`#setup`, `#call`):**
   - Built-in scenarios: **Digital Arrest**, **Fake Bank / KYC**, **UPI Refund**, **Fake Job Offer**, **Fake Customer Support**, and **Electricity Bill Scam**, plus dynamically generated scenarios from Scam Detective.
   - Languages: **English**, **Hindi**, **Hinglish**, and **Marathi (experimental)** powered by `gemini-4-live` over WebSockets.
   - Three difficulty levels (`beginner`, `intermediate`, `advanced`), explicit simulation disclosure, fictional personas, `000000` placeholders, and `risky()` real-time sensitive-number interruption.
2. **Scam Detective (`#detective`):**
   - Accepts pasted suspicious SMS/WhatsApp/email text and/or uploaded screenshots (PNG/JPG/WebP) or voice notes (MP3/WAV/OGG/M4A, max 10 MB).
   - Returns risk level (`low`, `medium`, `high`, `insufficient_information`), exact suspicious quotes & explanations, plain-language manipulation techniques, independent verification steps, and honest uncertainty limits. Never opens links or claims definitive safety/fraud.
3. **Scam-to-Simulation (`POST /api/detective/generate-scenario`):**
   - One-click **"Practise a similar scam"** strips personal info (`scrub_pii` + sanitization prompt) and generates a fictional live training scenario ready to call immediately.
4. **AI Referee (`#debrief/<id>`):**
   - Evaluates 6 dimensions: questioning identity, protecting sensitive info, recognising urgency/threats, avoiding payment requests, attempting independent verification, and ending safely.
   - Produces overall training score (labeled as a training indicator, not a validated fraud-risk prediction), belt tier, category-wise breakdown, what was handled correctly, mistakes with verbatim verified transcript quotes, missed red flags, and recommendations.
5. **Personal Scam Coach (`#progress`):**
   - Persistent SQLite (or Cloud Firestore) storage of completed sessions, score trend, belt progression, recurring weaknesses, tailored next-scenario suggestions, one-click scenario repeat, and delete saved history.
6. **Help & Official Reporting (`#help`):**
   - Practical India guidance for money already transferred, contacting banks via official channels, **1930** helpline, **https://cybercrime.gov.in**, and **https://sancharsaathi.gov.in**, with an explicit non-affiliation notice.

## Project Structure

- `backend/main.py` — FastAPI app, `/api/health`, `/healthz`, `/api/progress`, `/api/detective/*`, `/api/sessions`, `/api/settings`
- `backend/config.py` — Env config, `v1beta` `genai.Client`, redacting JSON logger
- `backend/scenarios.py` — Built-in scenario registry
- `backend/director.py` — Scam Director prompt, `end_simulation` tool, `risky()` guard
- `backend/live_session.py` — `/ws/call` bidirectional audio/transcript proxy + server-side auto-Referee
- `backend/scam_detective.py` — Multimodal + text Scam Detective & PII-scrubbed scenario generator
- `backend/referee.py` — 6-dimension Referee evaluation & verbatim quote verifier
- `backend/file_analysis.py` — Legacy `/api/analyze-file` wrapper
- `backend/database.py` — `StorageRepository` (`SQLiteRepository` and `FirestoreRepository`)
- `backend/auth.py` — Firebase ID token auth + local anonymous HMAC session fallback + rate limits
- `frontend/index.html`, `frontend/css/styles.css`, `frontend/js/*.js` — Responsive, zero-build modular web app
- `tests/test_core.py`, `tests/test_api.py`, `tests/test_ws.py` — Automated offline + mocked suites

## Run Locally (Python 3.11+, Chrome/Edge/Firefox)

```powershell
copy .env.example .env        # Paste your Gemini API key after GEMINI_API_KEY=
pip install -r backend/requirements.txt
cd backend
uvicorn main:app --reload --port 8000
```

Open http://localhost:8000 (microphone access requires `localhost` or `https`; use headphones).

## Testing

### Automated Offline & Mocked Tests
```powershell
python tests/test_core.py
python -m pytest tests/ -v
```

### Live End-to-End Verification Checklist
1. Check `GET /api/health` (`ok: true`, `gemini_key_set: true`).
2. Paste or upload a suspicious message in **Scam Detective** → verify risk level, exact quotes, and techniques.
3. Click **Practise a similar scam** → answer the generated call → speak back, resist or test `000000` → end call.
4. Confirm **Debrief** displays all 6 categories, verified evidence quotes, and updates **My Progress** weaknesses/recommendations.
5. Verify **Delete saved history** clears session history cleanly.

## Deploy to Google Cloud Run

```bash
printf "%s" "YOUR_GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-
firebase deploy --only firestore:rules,firestore:indexes
gcloud run deploy chaukanna \
  --source . \
  --region asia-south1 \
  --allow-unauthenticated \
  --timeout=600 \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest \
  --set-env-vars STORAGE_BACKEND=firestore,FIRESTORE_PROJECT=YOUR_PROJECT_ID
```

Note: Serve the frontend directly from Cloud Run so `/ws/call` runs over same-origin `wss://` (Firebase Hosting rewrites do not reliably carry WebSockets).
