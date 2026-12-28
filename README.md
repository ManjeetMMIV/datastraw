# Aria: voice support agent for Aura Skincare

Aria answers customer calls in the browser, in English, Hindi or Hinglish. She looks up orders, cancels them when the policy allows it, and hands the call to a person when it does not. A control panel changes how she speaks, and every call is saved with a transcript, a structured record and a quality score.

**Live app:** https://datastraw-iota.vercel.app

## Try it in two minutes

1. Open the link in Chrome, click **Start Call** and allow the microphone. Headphones give the cleanest audio.
2. Say "Where is my order?" and use an order ID and phone digits from the **Test helper** box.
3. Ask to cancel ORD-103, then call back and ask about it again. It stays cancelled until you click **Reset demo data**.
4. Move the speed slider or change the tone while Aria is on the call. It applies from her next reply.
5. End the call to see its record and quality score. **Call history** keeps every call.

## How it works

```mermaid
flowchart LR
    B[Browser<br>microphone, transcript,<br>control panel]
    S[FastAPI on Vercel<br>rules, prompt, records]
    O[OpenAI Realtime<br>gpt-realtime-2.1-mini]
    D[(Neon Postgres)]
    L[gpt-6-luna]
    B -- "1. start call + settings" --> S
    S -- "2. API key, prompt, tools" --> O
    B <-- "3. live audio and events (WebRTC)" --> O
    B -- "4. tool request" --> S
    S <--> D
    B -- "5. end call" --> S
    S -- "summary and score" --> L
```

Audio goes straight between the browser and OpenAI, which keeps replies fast. The API key stays on the server. When Aria wants to use a tool, the browser passes the request to the server, and the server decides.

## Where to find things

| If you want to see | Look in |
|---|---|
| The rules: verify first, confirm before cancelling, refuse non-Processing orders | `aria/tools.py` |
| How each setting changes Aria's words, and why policy wins | `aria/prompt.py` |
| The call record and quality score | `aria/records.py` |
| Interruptions, silence, response time, error handling | `public/js/call.js` |
| The control panel | `public/js/panel.js` |
| How she keeps to the customer's language | `aria/language.py` |
| Policies and sample orders | `aria/brand.py` |
| Routes and error messages | `main.py` |
| Models, limits and prices | `aria/config.py` |

## Rules the code enforces

- **Verify first.** Order details are returned only when the order ID and phone digits match. A wrong ID and wrong digits give the same answer, so nobody can test which orders exist. Lookups lock after five failures.
- **Confirm before cancelling.** The first `cancel_order` request only makes Aria ask. The order is cancelled only if the customer has spoken again since the question.
- **Processing only.** The status check is inside the SQL `UPDATE`.
- **Handoffs use verified data.** The customer and order on the handoff card come from the database, not from the model.

## My option: call quality score (Section 4, C)

It helps the support manager, who cannot listen to every call. After each call a second model checks Aria's lines against the policies and the tool results, and lists any line that broke a rule. Code then drops every quote that is not really in the transcript and subtracts fixed points per rule, so a score can always be traced to a line. Calls under 80 are marked for review. I chose it because one wrong promise about a refund costs a brand more than a slow answer, and it is the kind of mistake nobody notices until the customer calls back.

## Run it locally

You need Python 3.12 or newer, an OpenAI API key with credit, and a Postgres database (a free [Neon](https://neon.com) project works).

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS or Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env            # macOS or Linux: cp. Then fill in the two values.
python scripts/setup_db.py        # creates the tables and loads the orders
uvicorn main:app --reload
```

Open http://localhost:8000. Chrome allows the microphone on localhost.

**Deploy:** import the repository in Vercel and set `OPENAI_API_KEY`, `DATABASE_URL` and `BUDGET_USD`. No build settings are needed.

## Tests

| Command | What it checks | Cost |
|---|---|---|
| `python -m pytest -n 6` | Rules, routes, error messages, score arithmetic | Free |
| `python scripts/guardrail_eval.py` | 18 scripted customers against the real model, in text | About 2 cents |
| `python scripts/score_eval.py` | Whether the score catches five planted mistakes and leaves three good calls alone | Under 1 cent |

## Good to know

- **Response time** is measured from the end of the customer's speech to Aria's first sound. OpenAI reports the end of speech only after 0.5 seconds of silence, so the app adds that half second back. Measured on the live app: a median of 1.5 seconds over 7 replies in two calls, ranging from 1.2 to 1.9.
- **Spending limit.** The app adds up the cost of every call and stops new ones at `BUDGET_USD`. Calls last at most four minutes.
- **Voice** cannot change during a call, because OpenAI locks it once Aria has spoken. The panel says so.
- **Settings** are saved per browser, so two people testing at once do not affect each other. Orders and call history are shared.

## Known limits

- The browser reports the transcript, the number of customer turns and the token usage. Someone could tamper with their own browser, although they still could not see or cancel an order without its phone digits.
- Code guarantees that the customer answered before a cancellation. Whether the answer was a real "yes" is the model's judgement.
- When a customer switches language, Aria's first words can still be in the old one. The server detects the switch from the transcript, which arrives just after she starts, and corrects her from there.
- When a customer interrupts, the transcript shows Aria's full sentence marked as cut off, including words that were not heard.
- Call history has no login, because this is a demo with made-up customers.
