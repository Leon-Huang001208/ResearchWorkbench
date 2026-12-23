const QA = 'alphadesk';

export const qaEnabled = runtime => runtime?.execution_engine === QA;
export const isQASession = session => session?.mode === 'fingpt' && session.execution_engine === QA;
export const isSpecialistSession = session => session?.mode === 'fingpt' && session.research_mode === 'specialist' && !isQASession(session);

export function researchSessionPage(session) {
  if (session.mode === 'claw') return 'claw';
  if (session.fingpt_terminal) return 'fingpt';
  if (isQASession(session)) return 'qa';
  if (isSpecialistSession(session)) return 'specialist';
  return 'fingpt';
}

export function visibleResearchSessions(sessions, enabled) {
  return enabled ? sessions.filter(session => session.mode !== 'fingpt' || session.fingpt_terminal || isQASession(session) || isSpecialistSession(session)) : sessions;
}

export function fingptReplacement(session, sessionId = '') {
  if (session?.fingpt_terminal) return '#/fingpt?session=' + encodeURIComponent(sessionId) + '&view=ask';
  if (isQASession(session) || isSpecialistSession(session)) {
    return `#/${researchSessionPage(session)}?session=${encodeURIComponent(sessionId)}`;
  }
  return '#/qa';
}

// Existing financial handoffs carry a session id and retain their frozen scope.
export const isNativeFinGPTEntry = (route, enabled = globalThis.__RWB_FINGPT_WORKSPACE__ === true) => enabled && !route.terminal && ['fingpt', 'qa'].includes(route.page) && !route.sessionId && (!route.projectId || route.projectId === 'default') && route.clawView !== 'projects';
