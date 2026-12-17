# Contact Profile Agent

A local sales preparation tool that builds contact profiles from emails, meeting transcripts, and teammate notes. It extracts evidence into claims, then synthesizes a profile with citations, confidence levels, and noted conflicts or changes.

## Features

- Contact profiles with evidence citations and source inspection.
- Incremental extraction and profile refreshes when source material changes.
- Automatically import available Google Meet transcripts attached to recent Calendar events and update profiles of matching invited contacts.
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

### Synthetic data

The checked-in `backend/data/synthetic_crm.json` is the default seed. To regenerate that file from the project root, run `python backend/data/generate_dataset.py`. This overwrites the JSON file; it does not replace an existing database. The demo reset also removes imported messages and custom contacts and users.

## Architecture and cost

Raw emails, transcripts, and notes are stored in SQLite and linked to a contact. A deterministic hygiene stage filters noise, strips repeated email content, and chunks transcripts. The extraction stage sends each cleaned source to the LLM to produce atomic claims with attribution and source excerpts; claims and content hashes are stored in SQLite. A second LLM call synthesizes the contact's chronological claims into a structured profile. The resulting profile and token usage are saved as a new version, and the API resolves claim IDs into citations for the React UI.

Cleaning and filtering require no LLM calls. Hashes let extraction reuse claims for unchanged sources and process only new or edited material; deleted sources are removed locally. Synthesis uses compact claims instead of complete raw threads, although it still runs over the contact's claims on each refresh. Background updates are debounced per contact, and refresh responses report cache hits and token usage. Sources that yielded no claims are not currently cached and can be extracted again.

## Evidence and failure handling

- **Noisy threads:** Rules filter common automated messages and remove quoted replies, banners, and footers before extraction. These heuristics can also miss noise or remove useful text.
- **Unverified speakers:** Transcript labels carry verification hints; extraction is instructed to distinguish ambiguous speakers from the contact. Synthesis is instructed to lower confidence and flag claims needing verification.
- **Contradictions:** Synthesis receives claims in chronological order and is instructed to favor newer direct statements or explicit corrections and document changes. This is model-driven, not a guaranteed resolution.
- **Deletions:** Deleted notes and sources filtered as noise have their claims removed on refresh, followed by profile synthesis. If synthesis fails, the previous profile remains active and can be stale.
- **Citations:** Claims include excerpts and source IDs. The synthesizer removes citation IDs absent from the evidence ledger, but does not verify semantic support or remove a statement left without citations.
- **Failures:** Individual extraction failures are reported and may allow partial synthesis when claims exist; repeated timeouts abort the refresh. Synthesis errors retain the last saved profile and set an error status. The in-memory queue is not durable, and a later update can cancel an in-progress background task.

## Trade-offs and scaling

SQLite, local files, and an in-process queue keep the demo easy to run, but limit durability and coordination across workers. At larger scale, use a managed database, durable job queue, shared locking, and incremental synchronization with pagination. Add authenticated, permission-aware profile generation, secure token storage, monitoring, evaluation of grounding and attribution, and stronger citation validation before handling real multi-user data. The LLM-based synthesis is flexible but can make mistakes; human review and measured quality checks are important.

## Gmail integration

Gmail is optional. Enable the Gmail API, Google Calendar API, and Google Drive API in Google Cloud, configure the OAuth consent screen, and create an OAuth client with `http://localhost:8000/api/gmail/callback` as an authorized redirect URI. Place the downloaded credentials at `backend/gmail_credentials.json`. For an external app in testing, add your Gmail address as a test user.

In the app, create and select a user whose email matches the Gmail account, connect Gmail, then open a contact and sync. Sync reads up to 50 recent matching messages; attachments and HTML-only messages are skipped. Imported content may be sent to the configured LLM provider during profile refresh.

Automatic transcript sync runs every five minutes while the backend is running and looks back 30 days. It matches Calendar invitee email addresses to existing contacts, and imports accessible Google Docs attachments whose titles contain “transcript” on Google Meet events. A transcript must have been enabled and attached by Google. Existing Gmail connections must disconnect and reconnect to grant Calendar and Meet-created Drive file access. Imported transcripts are visible to the connected user and may be sent to the configured LLM. Matching uses invitees, who may not have attended; speaker labels are unverified.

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
