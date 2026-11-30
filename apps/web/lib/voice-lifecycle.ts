import { Room, getLogger } from 'livekit-client';

export function createVoiceRoom(sessionId: string, isClosing: () => boolean) {
  // A separate SDK logger keeps this normalization local to one room instance.
  const loggerName = `merchantsave:${sessionId}:${crypto.randomUUID()}`;
  const logger = getLogger(loggerName);
  const originalFactory = logger.methodFactory;
  logger.methodFactory = (method, level, name) => {
    const output = originalFactory(method, level, name);
    const closingOutput = originalFactory('debug', level, name);
    return (...args: unknown[]) => {
      const message = args[0];
      const expectedClose = typeof message === 'string' &&
        /DataChannel error on (?:lossy|reliable):.*User-Initiated Abort|publisher data channel '(?:LOSSY|RELIABLE|DATA_TRACK_LOSSY)' closed unexpectedly/i.test(message);
      // SCTP may abort after sendLeave, before the SDK marks its engine closed.
      // Keep diagnostics, but do not report an intentional hangup as a call failure.
      if (method === 'error' && isClosing() && expectedClose) closingOutput(...args);
      else output(...args);
    };
  };
  logger.setLevel(logger.getLevel());
  return new Room({adaptiveStream: true, dynacast: true, loggerName});
}
