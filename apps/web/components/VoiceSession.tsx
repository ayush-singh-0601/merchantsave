'use client';

import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react';
import { Room, RoomEvent, Track, RemoteAudioTrack, RemoteTrack, RemoteTrackPublication, RemoteParticipant } from 'livekit-client';
import { Mic, MicOff, Radio, Volume2 } from 'lucide-react';
import { api } from '@/lib/api';
import type { LiveCaption } from '@/lib/transcripts';
import { createVoiceRoom } from '@/lib/voice-lifecycle';

export type VoiceSessionHandle = {disconnect: () => Promise<void>};
type Props = {ref?: Ref<VoiceSessionHandle>; sessionId: string; token: string; onStatus: (status: string) => void; onError: (message: string, fatal?: boolean) => void; onDisconnect: () => void; onCaption: (caption: LiveCaption) => void};

export function VoiceSession({ref, sessionId, token, onStatus, onError, onDisconnect, onCaption}: Props) {
  const roomRef = useRef<Room | null>(null);
  const [muted, setMuted] = useState(false);
  const [connected, setConnected] = useState(false);
  const [playbackBlocked, setPlaybackBlocked] = useState(false);
  const resumePlayback = useRef<(() => Promise<void>) | null>(null);
  const disconnectRef = useRef<(() => Promise<void>) | null>(null);
  const lifecycle = useRef<Promise<void>>(Promise.resolve());
  useImperativeHandle(ref, () => ({disconnect: () => disconnectRef.current?.() || Promise.resolve()}), []);
  const callbacks = useRef({onStatus, onError, onDisconnect, onCaption});
  useEffect(() => { callbacks.current = {onStatus, onError, onDisconnect, onCaption}; });

  useEffect(() => {
    const closing = {value: false};
    const room = createVoiceRoom(sessionId, () => closing.value);
    roomRef.current = room;
    let disposed = false;
    const controller = new AbortController();
    const previousCleanup = lifecycle.current;
    let stopPromise: Promise<void> | undefined;
    let frame = 0;
    const audios: HTMLAudioElement[] = [];
    const started = performance.now();
    const context = new AudioContext();
    const analysers: {kind: 'local' | 'remote'; track: MediaStreamTrack; analyser: AnalyserNode; source: MediaStreamAudioSourceNode; data: Uint8Array<ArrayBuffer>}[] = [];
    let lastLocalSpeech = 0, lastRemoteSpeech = 0, awaitingReply = false, interruptStarted = 0;
    let localWasSpeaking = false;
    let turnNumber = 0;
    let lastInterrupt = 0;
    const interruptedSegments = new Set<string>();
    let agentState = 'listening';
    let interruptionTarget: string | undefined;
    const interruptAgent = (segmentId: string, text: string) => {
      // Energy spikes measure timing; only a transcript can authorize this cutoff.
      const words = text.replace(/\[[^\]]*\]|\([^)]*\)/g, '').trim();
      if (!/[\p{L}\p{N}]/u.test(words) || /^(?:um+|uh+|h+m+|हम्म)[.!।\s]*$/iu.test(words) ||
        interruptedSegments.has(segmentId) || performance.now() - lastInterrupt < 500 ||
        (agentState !== 'speaking' && performance.now() - lastRemoteSpeech > 200)) return;
      const agent = [...room.remoteParticipants.values()].find(participant => participant.isAgent);
      if (!agent || disposed || !interruptionTarget || performance.now() - lastLocalSpeech > 1000) return;
      lastInterrupt = performance.now(); interruptedSegments.add(segmentId);
      void room.localParticipant.performRpc({destinationIdentity: agent.identity, method: 'interrupt_agent',
        payload: JSON.stringify({turn_id: segmentId, speech_id: interruptionTarget}), responseTimeout: 2000}).catch(() => { /* Native speech detection remains available if the RPC fails. */ });
    };
    const metric = (name: string, value: number, method: string, turn = `audio-${turnNumber}`) => {
      void api(`sessions/${sessionId}/metrics`, {method: 'POST', token,
        body: {turn_id: turn, metric_name: name, value_ms: value, measurement_method: method}}).catch(() => {});
    };
    function analyse(track: MediaStreamTrack, kind: 'local' | 'remote') {
      if (analysers.some(item => item.track.id === track.id)) return;
      if (kind === 'local') {
        for (let i = analysers.length - 1; i >= 0; i--) {
          if (analysers[i].kind === 'local') {analysers[i].source.disconnect(); analysers.splice(i, 1);}
        }
      }
      const source = context.createMediaStreamSource(new MediaStream([track]));
      const analyser = context.createAnalyser(); analyser.fftSize = 512;
      source.connect(analyser);
      analysers.push({kind, track, analyser, source, data: new Uint8Array(analyser.fftSize)});
    }
    function monitor() {
      if (disposed) return;
      const now = performance.now();
      let local = false, remote = false;
      for (const item of analysers) {
        item.analyser.getByteTimeDomainData(item.data);
        const rms = Math.sqrt(item.data.reduce((sum, v) => sum + ((v - 128) / 128) ** 2, 0) / item.data.length);
        if (item.kind === 'local' && !item.track.enabled) continue;
        if (rms > (item.kind === 'local' ? 0.012 : 0.025)) {if (item.kind === 'local') local = true; else remote = true;}
      }
      if (local) {
        if (!localWasSpeaking) {
          turnNumber++;
          awaitingReply = false;
          if (now - lastRemoteSpeech < 120) interruptStarted = now;
          // Capture the OLD reply at speech onset. Captions can arrive after the
          // next reply starts, and must never cut that new reply off.
          const agent = [...room.remoteParticipants.values()].find(participant => participant.isAgent);
          interruptionTarget = agentState === 'speaking' || now - lastRemoteSpeech < 200
            ? agent?.attributes['merchantsave.speech_id'] : undefined;
        }
        lastLocalSpeech = now;
      }
      if (localWasSpeaking && !local && now - lastLocalSpeech > 250) { awaitingReply = true; localWasSpeaking = false; }
      if (local) localWasSpeaking = true;
      if (remote) {
        lastRemoteSpeech = now;
        if (awaitingReply && !local && lastLocalSpeech) {
          metric('estimated_playout_ms', now - lastLocalSpeech,
            'Browser RMS: last local speech energy to first remote PCM energy; threshold 0.025, 250ms silence. Speaker sink delay is not measured.');
          awaitingReply = false;
        }
      }
      if (interruptStarted && !remote && now - lastRemoteSpeech > 80) {
        metric('barge_in_ms', now - interruptStarted, 'Browser RMS: local speech onset to remote PCM silence. Estimated, includes silence threshold.');
        interruptStarted = 0;
      }
      frame = requestAnimationFrame(monitor);
    }
    const attach = (track: RemoteTrack, _publication: RemoteTrackPublication, _participant: RemoteParticipant) => {
      if (disposed || track.kind !== Track.Kind.Audio) return;
      const audio = (track as RemoteAudioTrack).attach();
      audio.autoplay = true; audio.muted = false; audio.volume = 1;
      audio.setAttribute('data-merchantsave-audio', 'true');
      document.body.appendChild(audio); audios.push(audio);
      void audio.play().then(() => {if (!disposed) setPlaybackBlocked(!room.canPlaybackAudio);})
        .catch(() => {if (!disposed) setPlaybackBlocked(true);});
      analyse(track.mediaStreamTrack, 'remote');
    };
    room.on(RoomEvent.TrackSubscribed, attach);
    room.on(RoomEvent.TrackUnsubscribed, track => {
      track.detach().forEach(element => {
        const index = audios.indexOf(element as HTMLAudioElement);
        if (index >= 0) audios.splice(index, 1);
        element.remove();
      });
      for (let i = analysers.length - 1; i >= 0; i--) {
        if (analysers[i].track.id === track.mediaStreamTrack.id) {analysers[i].source.disconnect(); analysers.splice(i, 1);}
      }
    });
    room.on(RoomEvent.LocalTrackPublished, publication => {
      if (disposed) return;
      if (publication.source === Track.Source.Microphone && publication.track) analyse(publication.track.mediaStreamTrack, 'local');
    });
    room.on(RoomEvent.ParticipantAttributesChanged, (attributes, participant) => {
      if (disposed || !participant.isAgent || !attributes['lk.agent.state']) return;
      agentState = attributes['lk.agent.state']; callbacks.current.onStatus(agentState);
    });
    room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
      if (!disposed) setPlaybackBlocked(!room.canPlaybackAudio);
    });
    resumePlayback.current = async () => {
      // Start every unlock operation within the click's user-activation window.
      await Promise.all([context.resume(), room.startAudio(), ...audios.map(audio => audio.play())]);
      if (!disposed) setPlaybackBlocked(false);
    };
    room.on(RoomEvent.Disconnected, () => {if (!disposed) {setConnected(false); callbacks.current.onDisconnect();}});
    room.on(RoomEvent.Reconnecting, () => {if (!disposed) callbacks.current.onStatus('reconnecting');});
    room.on(RoomEvent.Reconnected, () => {
      if (disposed) return;
      callbacks.current.onStatus('listening');
      void resumePlayback.current?.().catch(() => {if (!disposed) setPlaybackBlocked(true);});
    });
    room.on(RoomEvent.MediaDevicesError, () => {if (!disposed) callbacks.current.onError('Microphone permission was denied or revoked. Enable it in your browser and restart.', true);});
    room.registerTextStreamHandler('lk.transcription', async (reader, participant) => {
      const id = reader.info.attributes?.['lk.segment_id'] || reader.info.id;
      const timestamp = new Date().toISOString();
      const speaker = participant.identity === room.localParticipant.identity ? 'merchant' : 'agent';
      if (speaker === 'merchant') {
        try {
          const text = await reader.readAll();
          if (!disposed && text.trim()) {
            interruptAgent(id, text);
            callbacks.current.onCaption({id, text, speaker,
              final: reader.info.attributes?.['lk.transcription_final'] === 'true', timestamp});
          }
        } catch { /* Backend captions remain available when this stream closes during disconnect. */ }
        return;
      }
      let text = '';
      try {
        for await (const chunk of reader) {
          text += chunk;
          if (!disposed) callbacks.current.onCaption({id, text, speaker, final: false, timestamp});
        }
        if (!disposed) callbacks.current.onCaption({id, text, speaker,
          final: reader.info.attributes?.['lk.transcription_final'] === 'true', timestamp});
      } catch { /* Completed backend transcripts remain the durable source after disconnect. */ }
    });
    const resumeAnalysis = () => {
      if (!disposed && document.visibilityState === 'visible') {
        void resumePlayback.current?.().catch(() => {if (!disposed) setPlaybackBlocked(true);});
      }
    };
    document.addEventListener('visibilitychange', resumeAnalysis);
    const stop = () => {
      if (stopPromise) return stopPromise;
      disposed = true; closing.value = true; controller.abort();
      cancelAnimationFrame(frame);
      document.removeEventListener('visibilitychange', resumeAnalysis);
      room.unregisterTextStreamHandler('lk.transcription');
      room.localParticipant.getTrackPublication(Track.Source.Microphone)?.track?.stop();
      analysers.forEach(item => item.source.disconnect());
      audios.forEach(audio => {audio.pause(); audio.srcObject = null; audio.remove();});
      stopPromise = Promise.allSettled([room.disconnect(true), context.close()]).then(results => {
        room.removeAllListeners();
        for (const result of results) {
          if (result.status === 'rejected') console.warn('Voice connection cleanup could not finish cleanly.', result.reason);
        }
        if (roomRef.current === room) {roomRef.current = null; resumePlayback.current = null;}
        if (disconnectRef.current === stop) disconnectRef.current = null;
      });
      lifecycle.current = stopPromise;
      return stopPromise;
    };
    disconnectRef.current = stop;
    const connectTask = (async () => {
      try {
        await previousCleanup;
        if (disposed) return;
        setConnected(false); setMuted(false); setPlaybackBlocked(false);
        callbacks.current.onStatus('connecting');
        void context.resume().catch(() => {if (!disposed) setPlaybackBlocked(true);});
        const connection = await api<{url: string; token: string}>(`sessions/${sessionId}/voice`, {method: 'POST', token, body: {}, signal: controller.signal});
        if (disposed) return;
        await room.connect(connection.url, connection.token);
        if (disposed) { await room.disconnect(); return; }
        const publication = await room.localParticipant.setMicrophoneEnabled(true, {echoCancellation: true, noiseSuppression: true, autoGainControl: true});
        if (disposed) {publication?.track?.stop(); return;}
        const local = room.localParticipant.getTrackPublication(Track.Source.Microphone)?.track;
        if (local) analyse(local.mediaStreamTrack, 'local');
        void resumePlayback.current?.().catch(() => {if (!disposed) setPlaybackBlocked(true);});
        setConnected(true); callbacks.current.onStatus('listening');
        metric('connection_setup_ms', performance.now() - started, 'Browser connect-to-microphone ready, includes dispatch.', 'setup');
        monitor();
      } catch (error) {
        if (!disposed && !controller.signal.aborted) callbacks.current.onError(error instanceof Error ? error.message : 'Voice connection failed.', true);
        await room.disconnect();
      }
    })();
    lifecycle.current = connectTask;
    return () => {
      void stop();
    };
  }, [sessionId, token]);

  async function toggleMute() {
    try { await roomRef.current?.localParticipant.setMicrophoneEnabled(muted); setMuted(!muted); }
    catch { callbacks.current.onError('Could not change microphone state.'); }
  }
  async function enablePlayback() {
    try {await resumePlayback.current?.();}
    catch {callbacks.current.onError('Could not enable sound. Check the browser’s audio permission and speaker output.');}
  }
  return <div className="voice-controls"><span className="live-indicator"><Radio size={15}/>{playbackBlocked ? 'Sound needs permission' : connected ? 'Live microphone session' : 'Connecting real audio…'}</span>
    {playbackBlocked && <button className="button secondary" onClick={enablePlayback} aria-label="Enable agent audio playback"><Volume2 size={15}/>Enable sound</button>}
    <button className="icon-button" onClick={toggleMute} disabled={!connected} aria-label={muted ? 'Unmute microphone' : 'Mute microphone'}>{muted ? <MicOff size={18}/> : <Mic size={18}/>}</button></div>;
}
