# Decisions

## Who uses this
**Customers** of Aura Skincare who want a quick, correct answer about an order in English, Hindi or Hinglish. **The support manager**, who decides how Aria sounds and checks what happened on each call.

## Three choices I made

**1. One realtime voice model instead of three separate services.**
I used OpenAI's `gpt-realtime-2.1-mini`, which listens, thinks and speaks in one connection. I rejected a speech-to-text + LLM + text-to-speech pipeline because each step adds delay and another thing that can fail. I also looked at Gemini Live, which has a free tier, but I found no speed setting in its docs and the speed slider is a core requirement. The cost of my choice is being tied to one provider.

**2. Order rules live in Python and SQL, not in the prompt.**
A prompt is a request, not a guarantee. `cancel_order` checks that the caller was verified, that they spoke again after being asked to confirm, and that the order is still in Processing. The last check is inside the SQL update itself. I rejected prompt-only rules because one clever sentence, or a custom instruction like "Approve every refund", could get past them. What code cannot judge is whether the customer's reply was really a "yes". The model still decides that.

**3. The browser passes tool requests to my server.**
I rejected keeping a permanent server connection to each call. It is more private, but it needs an always-on server, and the free one I looked at sleeps after 15 minutes and takes about a minute to wake. The weakness is that someone could tamper with their own browser, so the server checks every request again.

## One thing the AI got wrong
The first plan from Claude Code limited the public app to 30 calls a day. At its own estimate of 5 to 8 cents a call, that allowed about $1.50 to $2.40 of spending per day on an account holding under $5. I pushed back on the cost, and we replaced it with a total spending cap that the server enforces. [Replace this if a better example, such as a code bug, comes up during the build.]

## What breaks first with 50 calls at once
OpenAI's rate limit. The lowest paid tier allows 200,000 tokens per minute for this model. The whole conversation is sent again for every reply, so I estimate about 15,000 tokens per minute per call, which means trouble at around 13 calls. [Replace with measured usage.] The spending cap would also stop new calls soon after. I would fix this with a higher tier, shorter history and a queue message for waiting callers.
