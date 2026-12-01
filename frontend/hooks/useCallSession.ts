import { useState, useCallback, useRef, useEffect } from 'react';
import { apiService } from '@/services/api';
import { useAudioCapture } from './useAudioCapture';

export const useCallSession = () => {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [sessionStartTime, setSessionStartTime] = useState<number | null>(null);
  const [callError, setCallError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const [shouldSendAudio, setShouldSendAudio] = useState(true);

  // Callback for audio data - only send when it's caller time
  const handleAudioData = useCallback((data: Int16Array) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      if (shouldSendAudio) {
        wsRef.current.send(data.buffer);
      }
    }
  }, [shouldSendAudio]);

  const { isRecording, startCapture, stopCapture: stopAudioCapture, analyser } = useAudioCapture(handleAudioData);

  const startCall = async () => {
    setCallError(null);
    try {
      // 1. Create Session
      const session = await apiService.createSession();
      setSessionId(session.session_id);
      
      // Save to local storage for Dashboard access across tabs
      localStorage.setItem('active_session_id', session.session_id);

      // 2. Connect WebSocket
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const wsBaseUrl = baseUrl.replace(/^http/, 'ws');
      const wsUrl = `${wsBaseUrl}/ws/audio?session_id=${session.session_id}`;
      const ws = new WebSocket(wsUrl);
      
      ws.onopen = () => {
        setIsConnected(true);
        setSessionStartTime(Date.now());
        // 3. Start Audio Capture only after WS is open
        startCapture();
      };

      ws.onclose = () => {
        setIsConnected(false);
      };

      ws.onerror = (error) => {
        // Silent error
      };

      wsRef.current = ws;

    } catch (error) {
      // e.g. no voiceprint yet, or the backend is down: tell the user why nothing happened
      setCallError(error instanceof Error ? error.message : 'Could not start the call');
    }
  };

  const endCall = useCallback(() => {
    stopAudioCapture();
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setIsConnected(false);
    setSessionStartTime(null);
    
    // Clear localStorage to stop dashboard from polling
    localStorage.removeItem('active_session_id');
    
    setSessionId(null);
  }, [stopAudioCapture]);

  // End the call if the page unmounts mid-call (e.g. the user navigates away).
  // Without this the mic and WebSocket keep running with no End button.
  // A ref holds the latest endCall so this effect only runs on unmount.
  const endCallRef = useRef(endCall);
  useEffect(() => {
    endCallRef.current = endCall;
  }, [endCall]);
  useEffect(() => {
    return () => {
      // Only if a call is live, so mounting /call never clears another tab's session
      if (wsRef.current) endCallRef.current();
    };
  }, []);

  return {
    sessionId,
    isRecording,
    isConnected,
    sessionStartTime,
    callError,
    startCall,
    endCall,
    analyser,
    setShouldSendAudio  // Export so agent audio hook can control it
  };
};
