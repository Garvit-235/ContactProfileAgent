# Contact Profile Agent

A local sales preparation tool that builds contact profiles from emails, meeting transcripts, and teammate notes. It extracts evidence into claims, then synthesizes a profile with citations, confidence levels, and noted conflicts or changes.

## Features

- Contact profiles with evidence citations and source inspection.
- Incremental extraction and profile refreshes when source material changes.
- Teammate notes and corrections, including private notes in the demo interface.
- Synthetic CRM data and simulated events for exploring the workflow.
- Optional read-only Gmail sync for a selected contact.
- Gemini and mock LLM providers.

## Tech stack

React and Vite for the frontend; Python, FastAPI, SQLite, and the Google Gen AI SDK for the backend.

## Run locally

You need Python, Node.js and npm. From the project root, set up the backend:

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` file in the project root. To use Gemini, set:

```dotenv
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_api_key
```

Optionally set `GEMINI_MODEL` to a model available to your account. To run without a Gemini API key, use `LLM_PROVIDER=mock` instead; the mock provider is for demonstration and testing.

Start the backend from `backend/`:

```sh
uvicorn app.main:app --reload
```

In a second terminal, start the frontend:

```sh
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The backend runs at http://localhost:8000 and its API documentation is available at http://localhost:8000/docs. On first startup, the app initializes a local SQLite database and loads synthetic data if there are no contacts.

## Gmail integration

Gmail is optional. Enable the Gmail API in Google Cloud, configure the OAuth consent screen, and create an OAuth client with `http://localhost:8000/api/gmail/callback` as an authorized redirect URI. Place the downloaded credentials at `backend/gmail_credentials.json`. For an external app in testing, add your Gmail address as a test user.

In the app, create and select a user whose email matches the Gmail account, connect Gmail, then open a contact and sync. Sync reads up to 50 recent matching messages; attachments and HTML-only messages are skipped. Imported content may be sent to the configured LLM provider during profile refresh.

Tokens are stored locally in `backend/gmail_tokens/` and ignored by Git. Disconnecting removes the local token; revoke access in your Google account to invalidate it. Imported messages remain in the local database.

## Checks

Run the backend tests from `backend/` with the virtual environment activated:

```sh
python -m pytest -q
```

Build the frontend from `frontend/`:

```sh
npm run build
```

## Demo limitations

This is a local single-user demo, not a production-ready multi-user service. The user switcher is not authentication, and source visibility checks do not provide a secure authorization boundary. Do not expose the backend publicly or use sensitive data without addressing authentication, authorization, and deployment security. The synthetic dataset generator currently has an invalid user reference that causes several backend tests to fail.
