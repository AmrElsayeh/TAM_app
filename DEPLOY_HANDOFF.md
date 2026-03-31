# API Handoff (For Company Backend Engineer)

This folder (`apiChat/`) is ready to deploy as a public API service.

## 1) Run Locally
```bash
cd apiChat
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
# source .venv/bin/activate

pip install -r requirements-prod.txt
cp .env.example .env   # use copy on Windows
python -m uvicorn api:app --host 0.0.0.0 --port 8000
```

Health:
```bash
curl http://127.0.0.1:8000/health
```

## 2) Required Environment Variables
Set these in deployment environment:

- `OPENAI_API_KEY`
- `API_AUTH_KEY` (required for public deployment)
- `API_AUTH_ENABLED=true`
- `API_AUTH_HEADER=X-API-Key` (default header name)
- `CORS_ALLOW_ORIGINS` (comma-separated domains, or `*`)

## 3) Public Deployment Notes
- API is FastAPI + Uvicorn.
- Default port: `8000`.
- Keep `/health` open.
- All other endpoints are protected by API key if `API_AUTH_KEY` is set.

## 4) API Key Auth
Send header:
```http
X-API-Key: <API_AUTH_KEY>
```

Optional fallback supported:
```http
Authorization: Bearer <API_AUTH_KEY>
```

## 5) Endpoints Used by Mobile App
- `GET /health`
- `GET /meta/countries`
- `POST /assistant/reply`

Optional session APIs:
- `POST /session/start`
- `POST /session/{session_id}/chat`
- `POST /session/{session_id}/book`
- `GET /session/{session_id}`
- `DELETE /session/{session_id}`

## 6) Docker (Optional)
Build:
```bash
docker build -t saudi-tourism-apichat ./apiChat
```

Run:
```bash
docker run -p 8000:8000 --env-file ./apiChat/.env saudi-tourism-apichat
```

## 7) What Mobile Team Needs From Backend Team
After deployment, backend team should provide:

1. Public base URL, e.g. `https://api.company.com`
2. API key value for mobile app (`API_AUTH_KEY`)
3. Confirm header name (`X-API-Key`)

## 8) Mobile Build Command
Build Flutter app with backend URL + key:
```bash
flutter build apk --release \
  --dart-define=API_CHAT_BASE_URL=https://api.company.com \
  --dart-define=API_CHAT_AUTH_KEY=your_public_api_key_for_mobile
```

## 9) Quick Verification
```bash
curl -X POST https://api.company.com/assistant/reply \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your_public_api_key_for_mobile" \
  -d "{\"system_instruction\":\"test\",\"user_prompt\":\"User question: \\\"hello\\\"\",\"max_tokens\":64,\"temperature\":0.2}"
```
