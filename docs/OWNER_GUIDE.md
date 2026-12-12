# Bingo AI — Owner Guide

Welcome to **Bingo**, your personal Jarvis second brain! You don't need to know any tech terms or commands—just talk or type naturally in **English, Hinglish, or Hindi** in your Gemini app (or message your Bingo Telegram bot).

---

## 1. How Bingo works day-to-day

- **In Gemini (Typed or Live Voice):** Open your **`Bingo`** Gem and talk normally. Gemini automatically picks the right tool behind the scenes.
- **On Telegram:** Any message you send to your Bingo Telegram bot saves straight into your inbox with zero popups, and Bingo messages you there with daily briefs and deadline alerts.

---

## 2. What to say (phrases that work great)

### Start your day / check Today (`get_briefing`)
> Shows **only Today**: your `primary` tasks, deadlines literally due today, missed deadlines, your personal rules, 1–2 resurfaced ideas, and recent wins.
- *"What's on today?"* / *"Good morning, briefing"*
- *"Aaj kya karna hai?"* / *"Aaj ki list batao"* / *"Sirf aaj ka batao"*
- *"आज क्या करना है?"*

### See the big picture (`full_overview`)
> Shows **all three sections cleanly separated**: **1) Today**, **2) Goals**, and **3) Deadlines** (leaving your `secondary` backlog out of the way).
- *"Full overview"* / *"Big picture"* / *"Show my today, goals, and deadlines"*
- *"Poora overview do"* / *"Sab kuch dikhao"* / *"Saare goals aur deadlines batao"*
- *"पूरा ओवरव्यू"* / *"सब कुछ दिखाओ"*

### Save an idea, thought, tangent, or web research (`capture`)
> Tip for **Gemini Live (voice mode) on Android**: avoid saying *"take a note"* or *"set a reminder"* (Android opens Google Keep/Tasks instead). Use natural phrases like these:
- *"Bingo, yaad rakhna..."* / *"Likh le..."* / *"Dimag mein rakh..."*
- *"Save this thought..."* / *"Brain dump: ..."* / *"Idea hai..."*
- *"Look up X on the web and save what you find"* *(Bingo saves it with the `research` label)*

### Search your memory & wins (`search` & `get_item`)
> Finds things by **meaning** (even if you use different words!) as well as exact words, checking active items first, then dormant items, completed wins, and 1-line archived history.
- *"What did I say about accommodation paperwork?"*
- *"Did I save anything about Rust?"* / *"Dhundho..."* / *"Kya baat hui thi?"*
- *"How much have I completed? Give me an ego boost"*

### Manage your tasks, deadlines, and goals (`manage_plan`)
- **Add:**
  - *"Add buy detergent to everyday"* *(adds as `secondary` so Today stays clean)*
  - *"Add Update Resume under Summer Internship as primary"* *(adds straight to Today)*
  - *"Add a deadline: Submit DBMS report due Dec 15 at 5 PM"*
  - *"Create a goal: Get a summer internship"*
- **Promote / Demote Today:**
  - *"Suggest what else I should add to Today"*
  - *"Approve Review DBMS ER diagram for Today"* / *"Make buy detergent primary"*
  - *"Move buy detergent out of Today"* *(moves back to `secondary` without deleting)*
- **Focus & Steps:**
  - *"What should I do right now?"* / *"Abhi kya karoon?"* *(gives **one** task + its tiny 2-minute first step)*
  - *"Show me the sub-steps for updating resume"* *(sub-steps only appear when you ask)*
  - *"Break down Practice LeetCode"*
- **Update & Complete:**
  - *"I finished Update Resume"* / *"Ho gaya"* *(clears active list & adds a 1-line Completed Win)*
  - *"Move Hostel Form deadline to next Monday"* *(replaces the date)*
  - *"Change my Summer Internship plan to asking seniors for referrals"* *(saves a short core of the old plan)*
  - *"Make that ESP32 idea dormant"* *(stops its 3-day resurface cycle)*
  - *"Ping me about laundry detergent tomorrow at 10 AM"*
- **Personal Rules / Facts / People:**
  - *"Remember my rule: no heavy study after 11 PM"*
  - *"Remember that Arjun is my DBMS project partner"*

### Wrap up a chat (`log_session`)
- *"Log this session"* / *"Wrap up"* / *"Session save kar"*
*(If you forget, Bingo automatically saves a fallback summary after 30 minutes of silence.)*

---

## 3. Telegram automatic messages
- **3 Daily Briefs:** Sent at `09:00`, `14:00`, and `20:00` IST.
- **Low-Today Check (every 6 hours):** If Today has fewer than 3 `primary` tasks, Bingo asks if you want to promote a `secondary` task or add something.
- **Deadline Alerts:** `7 days`, `3 days`, `1 day`, morning of, and `1 hour` before. Missed deadlines are flagged so you decide what to do.
- **3-Day Dump/Research Cycle:** Resurfaces 1–2 ideas/research items every 3 days until you make them `dormant` or convert them to tasks.
- **Reply anytime:** Messaging your Telegram bot saves straight to your inbox.

---

## 4. Common fixes
- **Render feels slow on the very first message:** The free server sleeps after 15 minutes of zero traffic and takes ~30–60 seconds to wake up once. *(Our 5-minute Telegram scheduler also helps keep it warm!)*
- **Gemini didn't call Bingo in voice mode:** Start your sentence with *"Bingo..."* and avoid saying *"take a note"* or *"set a reminder"*.
- **Need to refresh Gemini's tool list after an update:** Go to **[gemini.google.com/customize/connectors](https://gemini.google.com/customize/connectors)** → **Remove** Bingo → **Re-add** it (`https://bingo-ai-cyyd.onrender.com/mcp`, Client ID `bingo-gemini`, Client Secret = `OWNER_API_TOKEN` from `.env`).
- **Backups:** Full database snapshots are saved automatically every night to your **`Bingo Backups`** folder in Google Drive.
