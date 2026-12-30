# CoCall

CoCall is an AI participant for sales and client calls. It joins a Google Meet, Zoom or Microsoft Teams call by link, keeps a speaker-attributed transcript in English, Hinglish and Indic languages, and answers when someone asks it. It also checks what is said against your own documents and trusted websites, and tells only you when something is wrong.

> **Status:** a working MVP. Every feature below is implemented and covered by automated tests. The acceptance runs on real calls are still in progress, so expect rough edges.

## What it does

| | |
| --- | --- |
| **Live transcript** | One record of who said what, in native script or in Latin letters. Download it as PDF, DOCX or Markdown, with an optional English translation. |
| **Answers in the meeting** | Anyone can write `@CoCall …` in the meeting chat, or say "Hey CoCall, …". It answers the same way it was asked, in the asker's language, and stops when someone talks over it. |
| **Private questions** | You and the people you give access can ask anything in the Companion Panel, including about documents the meeting must not see. |
| **Private corrections** | Claims made on the call are checked against your documents and, where they are public facts, against trusted websites. Corrections appear only in the Panel, with the evidence quoted. |
| **Documents, spreadsheets and decks** | Ask for a proposal, a tracker or a slide deck from the call and your files. Figures found in no source are flagged for you to review. |

CoCall never speaks or posts answers unless someone asks it to. When it joins, it always posts a notice that it is transcribing, and that notice can't be turned off.

## How it works

```mermaid
flowchart LR
  call["Meet, Zoom or Teams"] <--> recall["Recall.ai bot"]
  recall -- "audio per person, chat" --> backend["Backend<br/>FastAPI, one process"]
  backend -- "spoken answers, chat replies" --> recall
  backend <--> sarvam["Sarvam<br/>speech to text and back"]
  backend <--> llm["Language and decision models<br/>OpenRouter by default"]
  backend <--> aws["AWS<br/>S3 and Bedrock Knowledge Base"]
  backend <--> web["TinyFish<br/>web search and fetch"]
  backend <--> db[("Postgres")]
  panel["Companion Panel<br/>Next.js"] <-- "HTTP and live websocket" --> backend
  clerk["Clerk<br/>sign-in"] --- panel
```

1. The bot streams each person's audio separately, so the speaker is always known.
2. The backend finds the speech, has it transcribed, stores each Utterance, then pushes it to the Panel.
3. Every capability reads that one transcript: answers, claim checks, exports and documents.

Each outside service sits behind an interface of its own and is chosen in one file, [`backend/app/providers.py`](backend/app/providers.py). [Switching a provider](docs/agents/providers.md) explains how to change one.

### Privacy and safety

- **Uploads are private by default.** An Internal document never reaches the prompt of an answer given in the meeting, so no question can draw it out.
- **Identifiers are hidden from model providers.** Phone numbers, emails, bank details, credentials and similar are replaced with placeholders before a request leaves, then restored in the answer.
- **Web searches carry no names or private figures** from the call or your documents.
- **Uploaded files and web pages are treated as untrusted.** Files are parsed in a sandboxed process, and pages are screened for text that tries to instruct the AI.
- **Deleting takes effect at once.** Deleted meetings and documents stay in the Trash for 7 days, then are purged.

## Run it locally

### You need

- [uv](https://docs.astral.sh/uv/) (it installs Python 3.13), Node.js with npm, and [ngrok](https://ngrok.com/) with its authtoken set
- Docker, for the backend tests only
- Accounts for the services in the table below

| Service | Used for | Settings |
| --- | --- | --- |
| [Neon](https://neon.tech) or any Postgres | Database | `DATABASE_URL` |
| [Recall.ai](https://www.recall.ai) | Joining the call | `RECALL_API_KEY`, `RECALL_REGION_BASE_URL` |
| [Sarvam](https://www.sarvam.ai) | Speech to text, text to speech | `SARVAM_API_KEY` |
| [OpenRouter](https://openrouter.ai) | Language and decision models | `OPENROUTER_API_KEY` |
| AWS | Documents and generated files | `AWS_*`, `MATERIALS_BUCKET`, `KNOWLEDGE_BASE_*` |
| [TinyFish](https://agent.tinyfish.ai) | Web checks | `TINYFISH_API_KEY` |
| [Clerk](https://clerk.com) | Sign-in | `CLERK_SECRET_KEY`, `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` |
| [Langfuse](https://langfuse.com) (optional) | Tracing model requests | `LANGFUSE_*` |

These services charge for use, and a live call uses several of them at once. The limits per person and per meeting are listed under "Plan and cost limits" in [`.env.example`](.env.example).

### Start it

Copy the settings file and fill in your keys. Every setting is explained in it.

```bash
cp .env.example .env
```

Then start everything:

```bash
./dev.sh
```

This installs dependencies, migrates the database, opens an ngrok tunnel so Recall can reach your machine, and starts the backend and the frontend. Open <http://localhost:3000>, sign in and paste a meeting link. Logs are in `logs/`, and Ctrl-C stops everything.

> **Use your own database branch.** `./dev.sh` applies migrations to whatever `DATABASE_URL` points at.

## Check your changes

```bash
./check.sh
```

This runs formatting, linting, a complexity limit, strict type checks, architecture rules and every test, backend and frontend at the same time. The backend tests start a throwaway Postgres in Docker and call no outside service. To narrow it:

| Command | Runs |
| --- | --- |
| `./check.sh backend` | Backend only |
| `./check.sh frontend` | Frontend only |
| `./check.sh --fast` | Everything except the tests |

## Deploy

`./serve.sh` applies migrations and starts the backend. It reads its settings from the environment and refuses to start with development settings.

- **Run exactly one backend process.** Live transcripts, voice and rate limits are held in memory, and a second process refuses to start.
- **Use `https` for both** `PUBLIC_BASE_URL` and `FRONTEND_BASE_URL`.
- **Build the frontend separately**, with `npm run build` and `npm run start` in `frontend/`. Set `COCALL_BACKEND_URL` to the backend's address.

## Find your way around

```text
backend/app/     The backend, one package per area (speech, voice, answers, verifier, artifacts…)
backend/evals/   Measurements behind the choice of models and thresholds
backend/tests/   Tests, laid out like backend/app
frontend/        The Companion Panel (Next.js, Tailwind, shadcn/ui)
docs/adr/        Why the main decisions were made
docs/agents/     Architecture map, coding standards, switching providers
.scratch/        The spec, tickets and past reviews
```

Good places to start:

- [GLOSSARY.md](GLOSSARY.md): the words used in the code and the product
- [Architecture map](docs/agents/architecture.md): where code lives and what may depend on what
- [Runtime flows](docs/agents/flows/): what happens during a call, one file per area
- [Decision records](docs/adr/): for example [own speech pipeline](docs/adr/0005-own-stt-pipeline-on-sarvam.md), [voice](docs/adr/0015-voice-through-our-own-output-media-page.md) and [hiding identifiers](docs/adr/0017-identifiers-and-credentials-never-reach-a-model-provider.md)
- [Spec](.scratch/mvp/spec.md): scope, and what each stage must achieve on real calls

## Licence

No licence has been chosen yet, so all rights are reserved.
