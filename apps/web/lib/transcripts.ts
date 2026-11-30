import type { CallEvent, Mode } from './types';

export type LiveCaption = {id: string; text: string; speaker: 'merchant' | 'agent'; final: boolean; timestamp: string};

function speaker(event: CallEvent) { return event.actor === 'merchant' ? 'merchant' : 'agent'; }
function key(event: CallEvent) { return `${speaker(event)}:${event.payload.segment_id || event.payload.turn_id || event.id}`; }
function text(event: CallEvent) { return String(event.payload.text || '').trim().replace(/\s+/g, ' '); }
function overlaps(a: CallEvent, b: CallEvent) {
  const left = text(a), right = text(b);
  return !!left && !!right && (left.startsWith(right) || right.startsWith(left));
}

export function transcriptRows(events: CallEvent[], mode: Mode, captions: Record<string, CallEvent>) {
  const final = events.filter(e => e.type === 'transcript' &&
    (e.actor === 'merchant' || (mode === 'voice' ? e.payload.source === 'live_audio_transcription' : e.actor === 'agent')));
  const finalized = new Set(final.map(key));
  const drafts = new Map<string, CallEvent>();
  for (const event of events.filter(e => e.type === 'transcript_partial')) {
    drafts.set(key(event), {...event, timestamp: drafts.get(key(event))?.timestamp || event.timestamp});
  }
  // Both transports can render immediately. Reconcile SDK segment IDs with backend
  // turn/message IDs so losing one transport does not hide the other's captions.
  for (const caption of Object.values(captions)) {
    const same = [...drafts.values()].filter(e => speaker(e) === speaker(caption) && overlaps(e, caption) &&
      Math.abs(Date.parse(e.timestamp) - Date.parse(caption.timestamp)) < 3000)
      .sort((a, b) => Math.abs(Date.parse(a.timestamp) - Date.parse(caption.timestamp)) -
        Math.abs(Date.parse(b.timestamp) - Date.parse(caption.timestamp)))[0];
    if (same) {
      if (!same.payload.discarded && text(caption).length > text(same).length) {
        drafts.set(key(same), {...same, payload: {...same.payload, text: caption.payload.text}});
      }
    } else { drafts.set(key(caption), caption); }
  }
  const matched = new Set<number>();
  const visible = [...drafts.entries()].filter(([id, draft]) => {
    if (draft.payload.discarded || finalized.has(id) || !text(draft)) return false;
    const candidates = final.filter(e => speaker(e) === speaker(draft) && !matched.has(e.id) &&
      Date.parse(e.timestamp) >= Date.parse(draft.timestamp) - 500 &&
      Math.abs(Date.parse(e.timestamp) - Date.parse(draft.timestamp)) < 90000 && overlaps(e, draft))
      .sort((a, b) => Math.abs(Date.parse(a.timestamp) - Date.parse(draft.timestamp)) -
        Math.abs(Date.parse(b.timestamp) - Date.parse(draft.timestamp)));
    if (!candidates.length) return true;
    matched.add(candidates[0].id);
    return false;
  }).map(([, event]) => event);
  return [...final, ...visible].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
}
