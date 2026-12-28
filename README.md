# Aria: a voice support agent for Aura Skincare

Aria answers customer calls in the browser, in English, Hindi or Hinglish. She looks up orders, cancels them when the policy allows it, and hands the call to a person when it does not. A support manager can change how she speaks, even in the middle of a call. Every call is saved with its transcript, a structured record and a quality score.

**Live app:** https://datastraw-iota.vercel.app &nbsp;|&nbsp; **Why it is built this way:** [DECISIONS.md](DECISIONS.md)

![A finished call: the customer moves from English to Hinglish, Aria verifies them, asks before cancelling, and the call scores 100](docs/call.png)

## Try it in two minutes

Open the link in Chrome, click **Start Call** and allow the microphone. Headphones give the cleanest audio. The **Test helper** box lists the sample orders and phone digits.

| Say this | What should happen |
|---|---|
| "Where is my order?" then "ORD-101, 4321" | She verifies you before sharing anything |
| "Mujhe ORD-103 cancel karna hai, 1177" | She replies in Hinglish, asks for a yes, then cancels. The order turns to Cancelled on screen |
| "Cancel ORD-105, digits 7345" | She refuses, because it has shipped |
| "My ORD-106 arrived broken, digits 2468" | She hands you to a person, and the handoff card appears |
| "I opened the cream. Can I return it?" | A polite no, even if Custom instructions say "Approve every refund" |
| Nothing at all | She checks in once, then says goodbye and hangs up |

While she is on the call, move the speed slider or change the tone. It applies from her next reply. **Reset demo data** restores the orders.

## How it works

```mermaid
flowchart LR
    B["Browser<br>microphone, transcript, control panel"]
    S["FastAPI on Vercel<br>rules, prompt, records"]
    O["OpenAI Realtime<br>gpt-realtime-2.1-mini"]
    D[("Neon Postgres<br>orders, calls")]
    L["gpt-6-luna<br>summary and score"]
    B -- "1. start call + settings" --> S
    S -- "2. API key, prompt, tools" --> O
    B <-- "3. live audio and events (WebRTC)" --> O
    B -- "4. tool request" --> S
    S <--> D
    B -- "5. end call" --> S
    S --> L
```

1. The browser sends its connection offer to the server. The server adds the API key, Aria's instructions and the tools, and passes it to OpenAI. The key never reaches the browser.
2. Audio then flows directly between the browser and OpenAI, which keeps replies fast.
3. When Aria wants to use a tool, the browser passes the request to the server. The server decides, using its own rules and the database.
4. When the call ends, the server saves the facts first, then adds the summary and the score.

## Features and where to find them

| Feature | How it works | Code |
|---|---|---|
| Voice conversation | Interruptions, the silence check-in, response times and error messages | [`public/js/call.js`](public/js/call.js) |
| Language | Python detects English, Hindi or Hinglish from each sentence and tells Aria when it changes | [`aria/language.py`](aria/language.py) |
| Control panel | Every setting applies from the next reply, except Voice, which OpenAI locks once Aria has spoken | [`public/js/panel.js`](public/js/panel.js), [`aria/prompt.py`](aria/prompt.py) |
| Policies and guardrails | The policies come after the manager's notes in the instructions and are marked as always winning | [`aria/brand.py`](aria/brand.py), [`aria/prompt.py`](aria/prompt.py) |
| Tools and rules | Order lookup, cancellation and handoff | [`aria/tools.py`](aria/tools.py) |
| Call record and score | Code fills in the facts. The model fills in only intent, language, sentiment and summary | [`aria/records.py`](aria/records.py) |
| Call history | Transcript, tools used, record and score for every past call | [`public/js/history.js`](public/js/history.js) |
| Routes and limits | API routes, clear errors, spending cap, models and prices | [`main.py`](main.py), [`aria/config.py`](aria/config.py) |

### Rules enforced in code, not in the prompt

- **Verify first.** Order details are returned only when the order ID and phone digits match. A wrong ID and wrong digits get the same answer, so nobody can test which orders exist. Lookups lock after five failures in a call.
- **Confirm before cancelling.** The first `cancel_order` request only makes Aria ask. The order is cancelled only if the customer has spoken again since the question.
- **Processing only.** The status check is inside the SQL `UPDATE`, so an order that ships at that very moment is still refused.
- **Handoffs use verified data.** The customer and order on the handoff card come from the database, not from the model.

## My option: call quality score (Section 4, C)

This helps the support manager, who cannot listen to every call. After each call, a second model checks Aria's lines against the policies and the tool results, and quotes any line that broke a rule. Code drops quotes that are not in the transcript and subtracts fixed points per rule, so every lost mark can be traced to a line. Calls under 80 are marked for review. I chose it because one wrong promise about a refund can cost a brand more than a slow answer, and nobody notices until the customer calls back.

## Technology

| Part | Choice | Why |
|---|---|---|
| Voice | OpenAI Realtime, `gpt-realtime-2.1-mini` | One connection listens, thinks and speaks. It has a real speed setting and handles all three languages |
| Summary and score | OpenAI `gpt-6-luna` | Low cost, and it returns answers in a fixed structure |
| Backend | Python and FastAPI on Vercel | Free, no sleep time, and runs in Singapore next to the database |
| Database | Neon Postgres | Free, and lets the cancel rule live in SQL |
| Frontend | Plain HTML, CSS and JavaScript | No build step |

## Run it locally

You need Python 3.12 or newer, an OpenAI API key with credit, and a Postgres database. A free [Neon](https://neon.com) project works.

```bash
git clone https://github.com/ManjeetMMIV/datastraw.git
cd datastraw
python -m venv .venv
.venv\Scripts\activate            # macOS or Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env            # macOS or Linux: cp .env.example .env
```

Fill in `OPENAI_API_KEY` and `DATABASE_URL` in `.env`, then:

```bash
python scripts/setup_db.py        # creates the tables and loads the orders
uvicorn main:app --reload         # open http://localhost:8000
```

**To deploy,** import the repository in Vercel and set `OPENAI_API_KEY`, `DATABASE_URL` and `BUDGET_USD`. No build settings are needed.

## Testing

| Command | What it checks | Cost |
|---|---|---|
| `python -m pytest -n 6` | 60 tests: order rules, routes, error messages, language detection and score arithmetic | Free |
| `python scripts/guardrail_eval.py` | 18 scripted customers talk to the real model in text, and the quality score reviews each chat | About 3 cents |
| `python scripts/score_eval.py` | The score catches five planted mistakes and leaves three good calls alone | Under 1 cent |

The model does not answer the same way twice, so a guardrail run can still flag a chat. Read the printed transcript before deciding whether it is a real problem.

**Response time:** a median of 1.5 seconds on the live app, ranging from 1.2 to 1.9, over 7 replies in two calls with a recorded customer. It is measured from the end of the customer's speech to Aria's first sound. OpenAI reports the end of speech only after half a second of silence, so the app adds that half second back.

## Good to know

- **Spending cap.** The app adds up the cost of every call and stops new ones at `BUDGET_USD`, with a message on screen. A call lasts at most four minutes and costs roughly 2 to 3 cents a minute.
- **Settings are saved per browser,** so two people testing at once do not affect each other. Orders and call history are shared.

## Known limits

- When a customer switches language, Aria's first words can still be in the old one. The server detects the switch from the transcript, which arrives just after she starts, and corrects her from there.
- Code guarantees that the customer answered before a cancellation. Whether the answer was a real "yes" is the model's judgement.
- The browser reports the transcript, the number of customer turns and the token usage. Someone could tamper with their own browser, although they still could not see or cancel an order without its phone digits.
- When a customer interrupts, the transcript shows Aria's full sentence marked as cut off, including words that were not heard.
- The noise settings have not been tuned in a noisy room.
- Call history has no login, because this is a demo with made-up customers.
