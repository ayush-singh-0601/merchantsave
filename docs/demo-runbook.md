# Submission demonstration

Use this for the submitter's manual review and recording. It is not a claim that the checks have passed.

## Fresh package startup

1. Extract `merchantsave-private-handoff.zip` into a new directory for a private configured handoff, or use the source-only archive with your own `.env`.
2. Stop another MerchantSave instance using the same ports. Keep the configured private `.env`; do not show its contents while recording.
3. With Docker and Compose installed, run `docker compose up --build -d --wait` in the extracted `merchantsave` directory.
4. Inspect `docker compose ps -a`. The `init` service should have exited with code 0; web, backend and worker should be healthy. LiveKit must be running. Open http://localhost:3000.
5. Allow microphone access, accept the displayed consent, and make a real call. Healthy containers alone do not verify Gemini access or browser media transport.
6. After the review, run `docker compose down`. Saved records remain. Do not remove volumes unless you intend to erase their contents.

The provided Compose network is for a browser on the same machine. Internet and a Gemini key with model access and available quota are required.

## Six-minute walkthrough

| Time | Show | Evidence |
| --- | --- | --- |
| 0:00–0:30 | Explain the assignment: retain Soundbox merchants by understanding and solving their concern. | State that accounts/actions are synthetic, offers are disabled, and human support is a ticket fallback. |
| 0:30–2:30 | On an active account, say you want to return the Soundbox because only five or six payments arrive daily. Answer naturally, interrupt once, and ask a follow-up objection. | Relevant longer explanation, one question at a time, different follow-up reasoning, and no discount. Say explicitly that you choose to keep using it on the current plan. Show `Retained confirmed`. |
| 2:30–3:30 | In another call, make a final cancellation decision and confirm the actual cancellation question. | No continued pitch after the final decision. Show `Cancellation requested`, not completed cancellation. |
| 3:30–4:30 | Describe a faulty unit or billing discrepancy and request human help. | Safe checks where relevant; the spoken confirmation names a support ticket. Show human review pending and its handoff summary. |
| 4:30–5:15 | Switch Hindi/English/Hinglish and interrupt a longer explanation with a real word. | Agent listens and answers the new words; ordinary room noise does not consistently cut it off. |
| 5:15–6:00 | Open call history, download a record and explain the architecture. | Outcome agrees with actions and speech. Show estimated response times with sample counts; do not call them a guaranteed latency benchmark. |

Do not force the conversation into these timestamps. A natural call may take longer. Record actual interaction, never prerecorded speech presented as a live call. Capture the app window and audio with your usual screen recorder; check that the recording includes both voices. Do not include terminals containing credentials or private unrelated tabs.

## Important regression phrases

- “मेरे को अपना साउंड बॉक्स रिटर्न करवाना है।” → cancellation discovery, not unknown-request escalation.
- “मेरी दुकान में रोज पांच से छह ट्रांजैक्शंस होते हैं।” → low-usage concern; ask how those payments are checked.
- “यह काम नहीं कर रहा है।” → device fault, not low usage.
- “हाँ, कभी-कभी फोन चेक करता हूँ।” after a diagnostic question → continue discussion, not retained confirmed.
- “Main ise confirm karta hun.” → confirms only the exact business question that finished playing.
- On an account with an earlier cancellation request, describe a rental or low-use concern → tailored retention conversation first; no immediate ticket loop and no claim the earlier request was reversed.
- “Mere kaam ka itna hai nahi.” → low-usage concern, not an unknown request.
- Repeating a cancellation request during owner/permission checks → still the initial request, not exhausted retention attempts.
- “I have made my final decision. Cancel it.” → cancellation confirmation without another pitch.
- “मैं इसे मौजूदा प्लान पर जारी रखूंगा।” → explicit decision to keep, with charges unchanged.

If speech, captions, the pending action or the final record disagree, document the failure in [evaluation.md](evaluation.md) and resolve it before presenting that scenario as passed.
