import { useId, type ReactNode } from 'react';

const ICON_ELEMENTS: Record<string, ReactNode> = {
  /* Upgraded primary dock module icons (crisp geometry + subtle duotone fill) */
  navMarket: (
    <>
      <circle cx="12" cy="12" r="10"/>
      <path d="M5 5l2 3 3.5 1.5L12 13h2l1-5h6M2 11h4l1.5 5 3 1.5v4.3M15 21.5l-1-3.5 2.5-3h5"/>
    </>
  ),
  navAssets: (
    <>
      <path d="M6.25 4v3.25m0 8.25v4.5M12 3.5v4m0 8.5v4.5M17.75 5v3m0 7.5v4.5" />
      <rect x="4.5" y="7.25" width="3.5" height="8.25" rx="1" fill="currentColor" fillOpacity="0.14" />
      <rect x="10.25" y="7.5" width="3.5" height="8.5" rx="1" fill="currentColor" fillOpacity="0.26" />
      <rect x="16" y="8" width="3.5" height="7.5" rx="1" fill="currentColor" fillOpacity="0.14" />
    </>
  ),
  navIntel: (
    <>
      <circle cx="12" cy="12" r="2.25" fill="currentColor" fillOpacity="0.22" />
      <path d="M8.1 8.1a5.5 5.5 0 0 0 0 7.8M15.9 8.1a5.5 5.5 0 0 1 0 7.8" />
      <path d="M5.3 5.3a9.5 9.5 0 0 0 0 13.4M18.7 5.3a9.5 9.5 0 0 1 0 13.4" strokeOpacity="0.65" />
    </>
  ),
  navLogic: (
    <>
      <circle cx="12" cy="5.5" r="2.75" fill="currentColor" fillOpacity="0.16" />
      <circle cx="6" cy="18" r="2.5" fill="currentColor" fillOpacity="0.14" />
      <circle cx="18" cy="18" r="2.5" fill="currentColor" fillOpacity="0.14" />
      <path d="M10.8 8 7.2 15.6M13.2 8l3.6 7.6M8.5 18h7" />
    </>
  ),
  navStrategy: (
    <>
      <circle cx="12" cy="12" r="8.75" fill="currentColor" fillOpacity="0.09" />
      <polygon points="15.6 8.4 13.7 13.7 8.4 15.6 10.3 10.3 15.6 8.4" fill="currentColor" fillOpacity="0.22" />
      <circle cx="12" cy="12" r="1" fill="currentColor" stroke="none" />
    </>
  ),
  navReports: (
    <>
      <path d="M14 3.5H7.25A2.25 2.25 0 0 0 5 5.75v12.5a2.25 2.25 0 0 0 2.25 2.25h9.5A2.25 2.25 0 0 0 19 18.25V8.5L14 3.5Z" fill="currentColor" fillOpacity="0.11" />
      <path d="M14 3.5V8.5h5" />
      <path d="M8.5 12.25h7M8.5 15.75h4.75" />
    </>
  ),
  navTopics: (
    <>
      <polygon points="12 3.5 20.5 8 12 12.5 3.5 8 12 3.5" fill="currentColor" fillOpacity="0.16" />
      <path d="m3.5 12 8.5 4.5 8.5-4.5" />
      <path d="m3.5 16 8.5 4.5 8.5-4.5" />
    </>
  ),
  navCapability: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="2" fill="currentColor" fillOpacity="0.13" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="2" fill="currentColor" fillOpacity="0.13" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="2" fill="currentColor" fillOpacity="0.13" />
      <rect x="14.5" y="4.5" width="5.5" height="5.5" rx="1.4" transform="rotate(45 17.25 7.25)" fill="currentColor" fillOpacity="0.22" />
    </>
  ),
  pieChart: (
    <>
      <path d="M12 3.5A8.5 8.5 0 1 0 20.5 12H12V3.5Z" fill="currentColor" fillOpacity="0.12" />
      <path d="M14.5 3.8A8.5 8.5 0 0 1 20.2 9.5H14.5V3.8Z" fill="currentColor" fillOpacity="0.24" />
    </>
  ),
  globe: (
    <>
      <circle cx="12" cy="12" r="8.5" fill="currentColor" fillOpacity="0.1" />
      <ellipse cx="12" cy="12" rx="3.75" ry="8.5" />
      <path d="M3.8 12h16.4" />
    </>
  ),
  candles: (
    <>
      <path d="M6.5 4v3m0 8v5M12 3.5v4.5m0 8.5V20M17.5 5v2.5m0 7.5v5" />
      <rect x="4.75" y="7" width="3.5" height="8" rx="1" fill="currentColor" fillOpacity="0.12" />
      <rect x="10.25" y="8" width="3.5" height="8.5" rx="1" fill="currentColor" fillOpacity="0.24" />
      <rect x="15.75" y="7.5" width="3.5" height="7.5" rx="1" fill="currentColor" fillOpacity="0.12" />
    </>
  ),
  robot: (
    <>
      <path d="M12 4.25v2.25" />
      <circle cx="12" cy="3.5" r="0.9" fill="currentColor" stroke="none" />
      <rect x="4" y="6.75" width="16" height="12.5" rx="4.5" fill="currentColor" fillOpacity="0.12" />
      <rect x="7.25" y="10.25" width="9.5" height="5.25" rx="2.5" fill="currentColor" fillOpacity="0.18" stroke="none" />
      <circle cx="9.75" cy="12.85" r="1.05" fill="currentColor" stroke="none" />
      <circle cx="14.25" cy="12.85" r="1.05" fill="currentColor" stroke="none" />
      <path d="M2.25 11.75v2.5M21.75 11.75v2.5" strokeOpacity="0.55" />
    </>
  ),
  radar: (
    <>
      <circle cx="12" cy="12" r="2" fill="currentColor" fillOpacity="0.25" />
      <path d="M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7" />
      <path d="M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8" strokeOpacity="0.6" />
    </>
  ),
  newspaper: (
    <>
      <rect x="4" y="4.5" width="16" height="15" rx="2.5" fill="currentColor" fillOpacity="0.1" />
      <path d="M8 9h8M8 12.75h5M8 16h8" />
    </>
  ),
  network: (
    <>
      <circle cx="12" cy="5.5" r="2.5" fill="currentColor" fillOpacity="0.16" />
      <circle cx="6" cy="17.5" r="2.25" fill="currentColor" fillOpacity="0.14" />
      <circle cx="18" cy="17.5" r="2.25" fill="currentColor" fillOpacity="0.14" />
      <path d="M10.9 7.8 7.1 15.4M13.1 7.8l3.8 7.6M8.25 17.5h7.5" />
    </>
  ),
  flask: (
    <>
      <path d="M9.5 3.5h5M10.25 3.5v5.1L5.2 17.4a2.2 2.2 0 0 0 1.9 3.3h9.8a2.2 2.2 0 0 0 1.9-3.3l-5.05-8.8V3.5" />
      <path d="M7.2 14.75h9.6" />
    </>
  ),
  calendarClock: (
    <>
      <path d="M8 3v3M15 3v3M3.5 9.5h15M10.5 19.5H6a2.5 2.5 0 0 1-2.5-2.5V7.5A2.5 2.5 0 0 1 6 5h10a2.5 2.5 0 0 1 2.5 2.5v3" />
      <circle cx="16.75" cy="16.75" r="4.25" fill="currentColor" fillOpacity="0.14" />
      <path d="M16.75 14.75v2l1.4 0.9" />
    </>
  ),
  gauge: (
    <>
      <path d="M5.2 17.5a8.5 8.5 0 1 1 13.6 0" />
      <path d="m12 13.5 4.2-4.2" />
      <circle cx="12" cy="13.5" r="1.75" fill="currentColor" fillOpacity="0.22" />
    </>
  ),
  logout: (
    <>
      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
      <polyline points="16 17 21 12 16 7" />
      <line x1="21" y1="12" x2="9" y2="12" />
    </>
  ),
  milestones: (
    <>
      <path d="M6 3v18M10 5h9M10 12h6M10 19h9" />
      <circle cx="6" cy="5" r="1.5" fill="currentColor" stroke="none" />
      <circle cx="6" cy="12" r="1.5" fill="currentColor" stroke="none" />
      <circle cx="6" cy="19" r="1.5" fill="currentColor" stroke="none" />
    </>
  ),
  completedCircle: <circle cx="12" cy="12" r="8" />,
  spinner: (
    <>
      <circle cx="12" cy="12" r="8" opacity=".25" />
      <path d="M12 4a8 8 0 0 1 8 8" />
    </>
  ),
  pin: <path d="m8 3 8 0-1 6 4 4v2H5v-2l4-4-1-6ZM12 15v7" />,
  arrowUp: <path d="M12 20V4m-6 6 6-6 6 6" />,
  arrowDown: <path d="M12 4v16m-6-6 6 6 6-6" />,
  archive: (
    <>
      <rect x="3" y="3" width="18" height="5" rx="1" />
      <path d="M5 8v13h14V8M9 12h6" />
    </>
  ),
  question: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M9.5 9a2.5 2.5 0 0 1 5 0c0 1.8-2.5 2-2.5 4M12 16h.01" />
    </>
  ),
  listChecks: <path d="m3 6 1.5 1.5L7 4M10 6h11M3 12h4M10 12h11M3 18h4M10 18h11" />,
  chevronLeft: <path d="m14 6-6 6 6 6" />,
  chevronRight: <path d="m10 6 6 6-6 6" />,
  chevronDown: <path d="m6 9 6 6 6-6" />,
  arrowRight: <path d="M5 12h14m-6-6 6 6-6 6" />,
  pencil: <path d="m16 3 5 5M4 20l4-1L21 6l-4-4L4 15v5Z" />,
  stop: <rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor" stroke="none" />,
  check: <path d="m5 12 4 4L19 6" />,
  refresh: (
    <>
      <path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" />
      <path d="M21 3v5h-5" />
    </>
  ),
  shareUp: <path d="M12 16V3m-5 5 5-5 5 5M4 12v7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7" />,
  download: <path d="M12 3v12m-5-5 5 5 5-5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />,
  book: (
    <>
      <path d="M12 6.5v14M12 6.5c-2.6-2-6.2-2.2-8.5-1.4v13.2c2.3-.8 5.9-.6 8.5 1.7 2.6-2.3 6.2-2.5 8.5-1.7V5.1c-2.3-.8-5.9-.6-8.5 1.4Z" fill="currentColor" fillOpacity="0.1" />
    </>
  ),
  terminal: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="3" />
      <path d="m7 9 3 3-3 3m6 0h4" />
    </>
  ),
  compose: <path d="M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M16 3l5 5M9 15l4-1 9-9-3-3-9 9-1 4Z" />,
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="m16 16 5 5" />
    </>
  ),
  chat: (
    <>
      <path d="M20 14a3 3 0 0 1-3 3H9l-5 4V6a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3v8Z" />
      <path d="M8 8h8M8 12h5" />
    </>
  ),
  layers: <path d="m12 3 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5" />,
  grid: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="2" fill="currentColor" fillOpacity="0.12" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="2" fill="currentColor" fillOpacity="0.12" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="2" fill="currentColor" fillOpacity="0.12" />
      <rect x="14.5" y="4.5" width="5.5" height="5.5" rx="1.4" transform="rotate(45 17.25 7.25)" fill="currentColor" fillOpacity="0.22" />
    </>
  ),
  history: <path d="M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2" />,
  settings: (
    <>
      <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.38a2 2 0 0 0-.73-2.73l-.15-.09a2 2 0 0 1-1-1.74v-.51a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
      <circle cx="12" cy="12" r="3" fill="currentColor" fillOpacity="0.16" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="9.25" fill="currentColor" fillOpacity="0.08" />
      <path d="M12 11.25v4.5" />
      <circle cx="12" cy="8.25" r="0.85" fill="currentColor" stroke="none" />
    </>
  ),
  sidebar: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2.5" />
      <path d="M3 6.5A2.5 2.5 0 0 1 5.5 4H9v16H5.5A2.5 2.5 0 0 1 3 17.5v-11Z" fill="currentColor" fillOpacity="0.16" stroke="none" />
      <path d="M9 4v16" />
    </>
  ),
  panelSummary: (
    <>
      <rect x="3" y="3" width="18" height="18" rx="2.5" />
      <path d="M7 8h10M7 12h10M7 16h10" />
    </>
  ),
  panelRight: (
    <>
      <rect x="3" y="3" width="18" height="18" rx="2.5" />
      <path d="M15 3v18" />
    </>
  ),
  panelExpand: <path d="M15 3h6v6M9 21H3v-6M21 3l-8 8M3 21l8-8" />,
  panel: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M15 4v16" />
    </>
  ),
  close: <path d="m6 6 12 12M6 18 18 6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  arrow: <path d="M12 19V5m-6 6 6-6 6 6" />,
  chevron: <path d="m7 10 5 5 5-5" />,
  document: (
    <>
      <path d="M14 3.5H7A2.5 2.5 0 0 0 4.5 6v12A2.5 2.5 0 0 0 7 20.5h10a2.5 2.5 0 0 0 2.5-2.5V9l-5.5-5.5Z" fill="currentColor" fillOpacity="0.1" />
      <path d="M14 3.5V9h5.5M8.5 13h7M8.5 16.5h4.5" />
    </>
  ),
  company: <path d="M4 21V8h9v13M13 4h7v17M2 21h20M7 11h3M7 15h3M16 8h1M16 12h1M16 16h1" />,
  industry: <path d="M3 20V9l6 4V9l6 4V4h5v16H3ZM7 17h1M12 17h1M17 17h1" />,
  chart: <path d="M4 3v17h17M8 16v-5M13 16V7M18 16v-8" />,
  sliders: <path d="M3 6h7m4 0h7M3 12h12m4 0h2M3 18h3m4 0h11M10 3v6M15 9v6M6 15v6" />,
  slidersHorizontal: (
    <>
      <line x1="4" y1="8.5" x2="9.5" y2="8.5" />
      <line x1="14.5" y1="8.5" x2="20" y2="8.5" />
      <circle cx="12" cy="8.5" r="2.25" fill="currentColor" fillOpacity="0.18" />
      <line x1="4" y1="15.5" x2="7.5" y2="15.5" />
      <line x1="12.5" y1="15.5" x2="20" y2="15.5" />
      <circle cx="10" cy="15.5" r="2.25" fill="currentColor" fillOpacity="0.18" />
    </>
  ),
  palette: (
    <>
      <path d="M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8Z" />
      <circle cx="13.5" cy="6.5" r=".75" fill="currentColor" stroke="none" />
      <circle cx="17.5" cy="10.5" r=".75" fill="currentColor" stroke="none" />
      <circle cx="8.5" cy="7.5" r=".75" fill="currentColor" stroke="none" />
      <circle cx="6.5" cy="12.5" r=".75" fill="currentColor" stroke="none" />
    </>
  ),
  user: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 20a8 8 0 0 1 16 0" />
    </>
  ),
  shield: (
    <>
      <path d="M12 3 4.5 6.2v5.4c0 4.6 3.2 8.7 7.5 9.9 4.3-1.2 7.5-5.3 7.5-9.9V6.2L12 3Z" fill="currentColor" fillOpacity="0.1" />
      <path d="m9.5 12.2 1.8 1.8 3.4-3.6" />
    </>
  ),
  send: (
    <>
      <path d="M22 2 11 13" />
      <path d="m22 2-7 20-4-9-9-4 20-7Z" />
    </>
  ),
  plug: (
    <>
      <path d="M12 21v-4.5M9 8V3.5M15 8V3.5" />
      <path d="M6.5 8h11v4a5.5 5.5 0 0 1-11 0V8Z" fill="currentColor" fillOpacity="0.14" />
    </>
  ),
  spark: (
    <path d="M12 2.5C12.7 8 16 11.3 21.5 12c-5.5.7-8.8 4-9.5 9.5-.7-5.5-4-8.8-9.5-9.5 5.5-.7 8.8-4 9.5-9.5Z" />
  ),
  cpu: (
    <>
      <rect x="4" y="4" width="16" height="16" rx="2.5" />
      <rect x="9" y="9" width="6" height="6" rx="1" />
      <path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 15h3M1 9h3M1 15h3" />
    </>
  ),
  flame: (
    <path d="M12.2 3.2c.4 3.1-1.8 4.8-3.2 6.4A5.7 5.7 0 0 0 7 14a5 5 0 0 0 10 0c0-2.5-1.3-4.6-2.5-6.1-.4 1.3-1.2 2.1-2.1 2.4.6-2.1.5-4.6-.2-7.1Z" fill="currentColor" fillOpacity="0.16" />
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
    </>
  ),
  moon: <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />,
  undo: (
    <>
      <path d="M9 14 4 9l5-5" />
      <path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11" />
    </>
  ),
  folder: <path d="M3 6h7l2 3h9v11H3V6Z" />,
  activity: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="3" fill="currentColor" fillOpacity="0.08" />
      <path d="M6.5 12.5h2.4l1.6-4.2 2.8 7.2 1.7-3H17.5" />
    </>
  ),
  database: (
    <>
      <ellipse cx="12" cy="5" rx="8" ry="3" />
      <path d="M4 5v7c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12v7c0 1.7 3.6 3 8 3s8-1.3 8-3v-7" />
    </>
  ),
  more: (
    <>
      <circle cx="5" cy="12" r="1" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1" fill="currentColor" stroke="none" />
      <circle cx="19" cy="12" r="1" fill="currentColor" stroke="none" />
    </>
  ),
  rename: <path d="M4 20h4l11-11-4-4L4 16v4ZM13 7l4 4" />,
  trash: <path d="M4 7h16M9 7V4h6v3M7 7l1 14h8l1-14M10 11v6M14 11v6" />,
  restore: <path d="M4 11a8 8 0 1 1 2 6M4 5v6h6" />,
  copy: (
    <>
      <rect x="9" y="9" width="12" height="12" rx="2" />
      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
    </>
  ),
  share: (
    <>
      <path d="M10 14a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
      <path d="M14 10a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
    </>
  ),
  thumbUp: <path d="M7 10v12M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z" />,
  thumbDown: <path d="M17 14V2M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z" />,
  bookmark: <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />,
  bookmarkFilled: <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" fill="currentColor" />,
  /* Canonical standardized icons (Module 5 — 24×24 / stroke 1.65) */
  save: (
    <>
      <path d="M5 3h11l5 5v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z" />
      <path d="M8 3v5h7V3" />
      <line x1="8" y1="15" x2="16" y2="15" />
    </>
  ),
  edit: (
    <>
      <path d="M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" />
      <path d="M18.375 2.625a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4Z" />
    </>
  ),
  checkCircle: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m8.5 12.2 2.4 2.4 4.8-5.1" />
    </>
  ),
  warning: (
    <>
      <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      <path d="M12 9v4" />
      <path d="M12 17h.01" />
    </>
  ),
  errorCircle: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m15 9-6 6" />
      <path d="m9 9 6 6" />
    </>
  ),
  eye: (
    <>
      <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  eyeOff: (
    <>
      <path d="M9.88 9.88a3 3 0 1 0 4.24 4.24" />
      <path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68" />
      <path d="M6.61 6.61A13.53 13.53 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61" />
      <line x1="2" y1="2" x2="22" y2="22" />
    </>
  ),
  minus: <path d="M5 12h14" />,
  redo: (
    <>
      <path d="m15 14 5-5-5-5" />
      <path d="M20 9H9.5A5.5 5.5 0 0 0 4 14.5A5.5 5.5 0 0 0 9.5 20H13" />
    </>
  ),
  chevronUp: <path d="m18 15-6-6-6 6" />,
  chevronsUpDown: (
    <>
      <path d="m7 15 5 5 5-5" />
      <path d="m7 9 5-5 5 5" />
    </>
  ),
  arrowLeft: <path d="M19 12H5m6 6-6-6 6-6" />,
  upload: <path d="M12 15V3m-5 5 5-5 5 5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />,
  externalLink: (
    <>
      <path d="M15 3h6v6" />
      <path d="M10 14 21 3" />
      <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
    </>
  ),
  listFilter: <path d="M3 6h18M7 12h10M10 18h4" />,
  filter: <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" />,
  arrowUpDown: <path d="M8 4v16m0-16-3.5 3.5M8 4l3.5 3.5M16 20V4m0 16-3.5-3.5M16 20l3.5-3.5" />,
  maximize: <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />,
  minimize: <path d="M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7" />,
  play: <polygon points="6 4 20 12 6 20 6 4" />,
  pause: (
    <>
      <rect x="6" y="4" width="4" height="16" rx="1" />
      <rect x="14" y="4" width="4" height="16" rx="1" />
    </>
  ),
  star: <polygon points="12 2.5 14.9 8.6 21.5 9.5 16.7 14.1 17.9 20.7 12 17.5 6.1 20.7 7.3 14.1 2.5 9.5 9.1 8.6 12 2.5" />,
  lock: (
    <>
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </>
  ),
  unlock: (
    <>
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 7.6-1.7" />
    </>
  ),
  key: (
    <>
      <circle cx="7.5" cy="15.5" r="4.5" />
      <path d="m11 12 9.5-9.5M17 6l2.5 2.5M14.5 8.5 17 11" />
    </>
  ),
  bell: (
    <>
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
      <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  calendar: (
    <>
      <rect x="3" y="4" width="18" height="18" rx="2" />
      <path d="M16 2v4M8 2v4M3 10h18" />
    </>
  ),
  trendingUp: (
    <>
      <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
      <polyline points="16 7 22 7 22 13" />
    </>
  ),
  trendingDown: (
    <>
      <polyline points="22 17 13.5 8.5 8.5 13.5 2 7" />
      <polyline points="16 17 22 17 22 11" />
    </>
  ),
  briefcase: (
    <>
      <rect x="3" y="7" width="18" height="13" rx="2" />
      <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
    </>
  ),
  table: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M3 10h18M9 4v16" />
    </>
  ),
  code: (
    <>
      <polyline points="16 18 22 12 16 6" />
      <polyline points="8 6 2 12 8 18" />
    </>
  ),
  signal: (
    <>
      <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="5.5" opacity="0.65" />
      <circle cx="12" cy="12" r="9" opacity="0.32" />
    </>
  ),
  voiceWave: <path d="M4 13v-2M8 17V7M12 20V4M16 16V8M20 14v-4" />,
  mic: (
    <>
      <rect x="9" y="2.5" width="6" height="11" rx="3" />
      <path d="M5.5 10.5a6.5 6.5 0 0 0 13 0M12 17v4M8.5 21h7" />
    </>
  ),
  micOff: (
    <>
      <path d="M9 5.5a3 3 0 0 1 6 0v5" />
      <path d="M15 10.5a3 3 0 0 1-.4 1.5M5.5 10.5a6.5 6.5 0 0 0 10.4 5.2M12 17v4M8.5 21h7M2.5 2.5l19 19" />
    </>
  ),
  paperclip: <path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48" />,
  image: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2.5" />
      <circle cx="8.5" cy="9" r="1.5" />
      <path d="m21 15.5-5-5L6 20" />
    </>
  ),
  zap: <path d="M13 2.5 4.5 13.5h6.5L10 21.5l9.5-11h-6.5L13 2.5Z" />,
};

export function hasShellIcon(name: string): boolean {
  return Object.hasOwn(ICON_ELEMENTS, name);
}

export function ShellIcon({ name, className = 'ui-icon' }: { name: string; className?: string }) {
  const glyph = hasShellIcon(name) ? ICON_ELEMENTS[name] : ICON_ELEMENTS.document;
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {glyph}
    </svg>
  );
}

export type ProviderBrandKey =
  | 'codex'
  | 'claude'
  | 'antigravity'
  | 'deepseek'
  | 'opencode'
  | 'openclaw'
  | 'hermes'
  | 'ollama'
  | 'workbuddy'
  | 'builtin'
  | 'local'
  | 'custom';

export function resolveProviderBrand(id?: string | null, kind?: string | null): ProviderBrandKey {
  const idRaw = String(id || '').toLowerCase();
  const kindRaw = String(kind || '').toLowerCase();

  // Match specific provider IDs/names FIRST (before generic kind like openai_compatible/desktop_app)
  if (idRaw.includes('__local__')) return 'local';
  if (idRaw.includes('__builtin__') || idRaw.includes('alphadesk') || idRaw.includes('builtin-dsh')) return 'builtin';
  if (idRaw.includes('ollama')) return 'ollama';
  if (idRaw.includes('workbuddy')) return 'workbuddy';
  if (idRaw.includes('claude') || idRaw.includes('anthropic')) return 'claude';
  if (idRaw.includes('antigravity') || idRaw.includes('builtin-agy') || /(^|[\s_-])agy($|[\s_-])/.test(idRaw)) {
    return 'antigravity';
  }
  if (
    idRaw.includes('external-dsh') ||
    idRaw.includes('external_dsh') ||
    idRaw.includes('deepseek') ||
    /(^|[\s_-])dsh($|[\s_-])/.test(idRaw)
  ) {
    return 'deepseek';
  }
  if (idRaw.includes('opencode')) return 'opencode';
  if (idRaw.includes('openclaw')) return 'openclaw';
  if (idRaw.includes('hermes')) return 'hermes';
  if (idRaw.includes('codex') || idRaw.includes('openai')) return 'codex';

  // Fallback to specific adapter/kind only when id does not identify a known brand
  if (kindRaw.includes('ollama')) return 'ollama';
  if (kindRaw.includes('workbuddy')) return 'workbuddy';
  if (kindRaw.includes('claude')) return 'claude';
  if (kindRaw.includes('antigravity')) return 'antigravity';
  if (kindRaw.includes('external_dsh') || kindRaw.includes('deepseek')) return 'deepseek';
  if (kindRaw.includes('opencode')) return 'opencode';
  if (kindRaw.includes('openclaw')) return 'openclaw';
  if (kindRaw.includes('hermes')) return 'hermes';
  if (kindRaw.includes('codex')) return 'codex';
  return 'custom';
}

function renderProviderMark(brand: ProviderBrandKey, uid: string): ReactNode {
  switch (brand) {
    // OpenAI official 6-petal hexagonal knot (adapts cleanly to light/dark via currentColor)
    case 'codex':
      return (
        <path
          fill="currentColor"
          d="M22.282 9.821a5.985 5.985 0 0 0-.516-4.91 6.046 6.046 0 0 0-6.51-2.9A6.065 6.065 0 0 0 4.981 4.18a5.985 5.985 0 0 0-3.998 2.9 6.046 6.046 0 0 0 .743 7.097 5.98 5.98 0 0 0 .51 4.911 6.051 6.051 0 0 0 6.515 2.9A5.985 5.985 0 0 0 13.26 24a6.056 6.056 0 0 0 5.772-4.206 5.99 5.99 0 0 0 3.997-2.9 6.056 6.056 0 0 0-.747-7.073zM13.26 22.43a4.476 4.476 0 0 1-2.876-1.04l.141-.081 4.779-2.758a.795.795 0 0 0 .392-.681v-6.737l2.02 1.168a.071.071 0 0 1 .038.052v5.583a4.504 4.504 0 0 1-4.494 4.494zM3.6 18.304a4.47 4.47 0 0 1-.535-3.014l.142.085 4.783 2.759a.771.771 0 0 0 .78 0l5.843-3.369v2.332a.08.08 0 0 1-.033.062L9.74 19.95a4.5 4.5 0 0 1-6.14-1.646zM2.34 7.896a4.485 4.485 0 0 1 2.366-1.973V11.6a.766.766 0 0 0 .388.676l5.815 3.355-2.02 1.168a.076.076 0 0 1-.071 0l-4.83-2.786A4.504 4.504 0 0 1 2.34 7.872zm16.597 3.855l-5.833-3.387L15.119 7.2a.076.076 0 0 1 .071 0l4.83 2.791a4.494 4.494 0 0 1-.676 8.105v-5.678a.79.79 0 0 0-.407-.667zm2.01-3.023l-.141-.085-4.774-2.782a.776.776 0 0 0-.785 0L9.409 9.23V6.897a.066.066 0 0 1 .028-.061l4.83-2.787a4.5 4.5 0 0 1 6.68 4.66zm-12.64 4.135l-2.02-1.164a.08.08 0 0 1-.038-.057V6.075a4.5 4.5 0 0 1 7.375-3.453l-.142.08L8.704 5.46a.795.795 0 0 0-.393.681zm1.097-2.365l2.602-1.5 2.607 1.5v2.999l-2.597 1.5-2.607-1.5z"
        />
      );
    // Anthropic / Claude official sunburst in terracotta orange (#D97757)
    case 'claude':
      return (
        <path
          fill="#D97757"
          d="M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 0 1-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z"
        />
      );
    // Google Antigravity official 4-color gradient swooping A-arch ribbon
    case 'antigravity': {
      const clipId = `${uid}-agy-clip`;
      const baseId = `${uid}-agy-base`;
      const greenId = `${uid}-agy-green`;
      const redId = `${uid}-agy-red`;
      const blueId = `${uid}-agy-blue`;
      const archPath =
        'M12 3.1c2.45 0 3.72 2.48 5.05 7.02 1.04 3.55 2.16 6.82 3.82 8.95.62.8.14 1.88-.88 1.88-2.06 0-3.95-1.88-5.34-4.46-1-1.86-1.82-2.92-2.65-2.92s-1.65 1.06-2.65 2.92C7.96 19.07 6.07 20.95 4.01 20.95c-1.02 0-1.5-1.08-.88-1.88 1.66-2.13 2.78-5.4 3.82-8.95C8.28 5.58 9.55 3.1 12 3.1Z';
      return (
        <>
          <defs>
            <clipPath id={clipId}>
              <path d={archPath} />
            </clipPath>
            <linearGradient id={baseId} x1="12" y1="3" x2="12" y2="21" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#FBBC05" />
              <stop offset="48%" stopColor="#4285F4" />
              <stop offset="100%" stopColor="#4285F4" />
            </linearGradient>
            <radialGradient id={greenId} cx="7.5" cy="9.2" r="7.5" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#34A853" />
              <stop offset="65%" stopColor="#34A853" stopOpacity="0.65" />
              <stop offset="100%" stopColor="#34A853" stopOpacity="0" />
            </radialGradient>
            <radialGradient id={redId} cx="15.8" cy="7.2" r="7.2" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#EA4335" />
              <stop offset="68%" stopColor="#EA4335" stopOpacity="0.72" />
              <stop offset="100%" stopColor="#EA4335" stopOpacity="0" />
            </radialGradient>
            <radialGradient id={blueId} cx="12" cy="15.5" r="8.8" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#4285F4" />
              <stop offset="60%" stopColor="#4285F4" stopOpacity="0.78" />
              <stop offset="100%" stopColor="#4285F4" stopOpacity="0" />
            </radialGradient>
          </defs>
          <g clipPath={`url(#${clipId})`}>
            <rect x="0" y="0" width="24" height="24" fill={`url(#${baseId})`} />
            <rect x="0" y="0" width="24" height="24" fill={`url(#${greenId})`} />
            <rect x="0" y="0" width="24" height="24" fill={`url(#${redId})`} />
            <rect x="0" y="0" width="24" height="24" fill={`url(#${blueId})`} />
          </g>
        </>
      );
    }
    // DeepSeek official whale silhouette in DeepSeek Blue (#4D6BFE)
    case 'deepseek':
      return (
        <path
          fill="#4D6BFE"
          fillRule="evenodd"
          clipRule="evenodd"
          d="M9.6 5.4c3.3 0 5.95 1.85 7.05 4.75.42 1.1 1.08 1.35 1.88.78.86-.62 1.82-2.08 2.58-3.43.28-.5.98-.32 1.02.25.09 1.32-.16 2.8-.95 3.95.92.38 1.65 1.12 2.02 2.05.22.54-.28 1.08-.84.9-1.2-.38-2.38-.98-3.22-1.7-.98 3.58-4.24 6.15-8.46 6.15-4.78 0-8.4-2.85-8.4-6.95C2.3 8.15 5.42 5.4 9.6 5.4Zm-2.1 5.25a1.15 1.15 0 1 0 0 2.3 1.15 1.15 0 0 0 0-2.3Zm3.65 3.85c-.62.88-1.65 1.38-2.82 1.38-.75 0-1.42-.2-1.98-.56-.32-.2-.16-.7.22-.68.92.04 2.15-.12 3.15-.74.55-.34 1.12-.12 1.43.6Z"
        />
      );
    // OpenCode layered geometric square monogram (crisp two-tone dark/slate)
    case 'opencode':
      return (
        <>
          <path
            fill="currentColor"
            fillRule="evenodd"
            clipRule="evenodd"
            d="M3.5 3.5h17v17h-17v-17Zm3.25 3.25v10.5h10.5v-10.5h-10.5Z"
          />
          <rect x="9.5" y="10.25" width="5" height="4.25" rx="0.5" fill="#64748B" />
        </>
      );
    // OpenClaw lobster/pincer claw mark in coral red (#EF4444)
    case 'openclaw': {
      const clawId = `${uid}-claw`;
      return (
        <>
          <defs>
            <linearGradient id={clawId} x1="4" y1="3" x2="20" y2="21" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#F87171" />
              <stop offset="50%" stopColor="#EF4444" />
              <stop offset="100%" stopColor="#DC2626" />
            </linearGradient>
          </defs>
          <path
            fill={`url(#${clawId})`}
            d="M6.4 3.5C3.7 5.2 2.5 8.5 3.8 11.4c.65 1.45 1.95 2.4 3.45 2.75-.65-1.15-.85-2.55-.35-3.8.42-1.08 1.3-1.85 2.35-2.2-.85-.75-1.2-2.05-.65-3.2.28-.6.68-1.08 1.15-1.42-1.18-.28-2.32-.12-3.35.47Zm11.2 0c-1.03-.59-2.17-.75-3.35-.47.47.34.87.82 1.15 1.42.55 1.15.2 2.45-.65 3.2 1.05.35 1.93 1.12 2.35 2.2.5 1.25.3 2.65-.35 3.8 1.5-.35 2.8-1.3 3.45-2.75 1.3-2.9.1-6.2-2.6-7.9Z"
          />
          <path
            fill={`url(#${clawId})`}
            fillRule="evenodd"
            clipRule="evenodd"
            d="M12 12.2c-3.45 0-6.25 2.15-6.25 4.85 0 1.95 1.45 3.45 3.65 3.95.8.18 1.68.25 2.6.25s1.8-.07 2.6-.25c2.2-.5 3.65-2 3.65-3.95 0-2.7-2.8-4.85-6.25-4.85Zm-2.15 3.6a1 1 0 1 0 0 2 1 1 0 0 0 0-2Zm4.3 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2Z"
          />
        </>
      );
    }
    // Hermes official winged feather mark in warm amber/gold (#F59E0B -> #D97706)
    case 'hermes': {
      const hermesId = `${uid}-hermes`;
      return (
        <>
          <defs>
            <linearGradient id={hermesId} x1="21" y1="5" x2="3" y2="20" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#F59E0B" />
              <stop offset="100%" stopColor="#D97706" />
            </linearGradient>
          </defs>
          <path
            fill={`url(#${hermesId})`}
            d="M20.9 5.2c-4.7.25-9.55 2.25-13.25 5.45C5.25 12.7 3.7 15.1 3.1 17.5c-.12.48.35.88.82.7 2.25-.85 4.45-2.3 6.25-3.95l-2.35 3.2c-.3.42.08.98.58.85 3.35-.85 6.85-2.95 9.15-5.75.32-.4-.02-.98-.52-.9l-3.05.5c2.95-1.55 5.45-3.8 7.3-6.12.28-.35.02-.86-.38-.83Zm-4.5 9.85c-2.25 1.55-4.85 2.75-7.45 3.35-.42.1-.46.68-.06.84 1.32.54 2.85.76 4.45.54 2.25-.3 4.2-1.45 5.38-3.08.3-.42-.05-.98-.55-.88l-1.77-.77Z"
          />
        </>
      );
    }
    // Ollama iconic minimalist llama silhouette (currentColor, crisp in both light & dark)
    case 'ollama':
      return (
        <>
          <path
            fill="currentColor"
            fillOpacity="0.1"
            stroke="currentColor"
            strokeWidth="1.65"
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M8.4 9.1C7.4 6.6 7.5 3.6 8.8 3.2c1.1-.35 2.15 1.35 2.45 3.45.45-.1.95-.1 1.5 0 .3-2.1 1.35-3.8 2.45-3.45 1.3.4 1.4 3.4.4 5.9 1.65.95 2.65 2.65 2.65 4.75 0 3.25-2.35 5.85-6.25 5.85s-6.25-2.6-6.25-5.85c0-2.1 1-3.8 2.65-4.75Z"
          />
          <circle cx="9.65" cy="12.6" r="0.95" fill="currentColor" />
          <circle cx="14.35" cy="12.6" r="0.95" fill="currentColor" />
          <path
            stroke="currentColor"
            strokeWidth="1.45"
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M11 14.95c.45.55 1.55.55 2 0M12 15.35v1.1"
          />
        </>
      );
    // WorkBuddy official emerald-teal cat-eared buddy emblem (matches WorkBuddy.app icon.icns)
    case 'workbuddy': {
      const wbBgId = `${uid}-wb-bg`;
      return (
        <>
          <defs>
            <linearGradient id={wbBgId} x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#00C896" />
              <stop offset="55%" stopColor="#10B981" />
              <stop offset="100%" stopColor="#22C55E" />
            </linearGradient>
          </defs>
          <rect x="2" y="2" width="20" height="20" rx="5.5" fill={`url(#${wbBgId})`} />
          <path
            fill="#FFFFFF"
            fillOpacity="0.96"
            d="M16.4 5.3c.32-.12.68.08.76.42l.78 3.2c1.12.74 1.86 1.88 2.06 3.24V16.5c0 2.75-2.25 5-5 5H8.2c-.95-1.15-1.6-2.48-1.92-3.95l-.8-1.45c-.36-.66-.1-1.48.55-1.84l-1.9-2.85c-.22-.33-.04-.78.36-.85l3.52-.55c1.12-.75 2.52-1.46 4.02-2.06l1.72-2.8c.2-.32.6-.44.92-.25l1.73 2.4Z"
          />
          <rect
            x="7.6"
            y="10.2"
            width="12.2"
            height="9.2"
            rx="4.2"
            transform="rotate(-26 13.7 14.8)"
            fill={`url(#${wbBgId})`}
          />
          <rect
            x="10.4"
            y="14.1"
            width="2.05"
            height="3.5"
            rx="1.02"
            transform="rotate(-26 11.4 15.85)"
            fill="#FFFFFF"
          />
          <rect
            x="14.7"
            y="12"
            width="2.05"
            height="3.5"
            rx="1.02"
            transform="rotate(-26 15.7 13.75)"
            fill="#FFFFFF"
          />
        </>
      );
    }
    default:
      return null;
  }
}

export function ProviderIcon({
  id,
  kind,
  size = 16,
  className = 'ui-icon',
}: {
  id?: string | null;
  kind?: string | null;
  size?: number;
  className?: string;
}) {
  const uid = useId();
  const brand = resolveProviderBrand(id, kind);
  if (brand === 'builtin') {
    return (
      <span className={className} data-provider-icon="builtin" aria-hidden="true">
        <ShellIcon name="layers" className="ui-icon" />
      </span>
    );
  }
  if (brand === 'local') {
    return (
      <span className={className} data-provider-icon="local" aria-hidden="true">
        <ShellIcon name="search" className="ui-icon" />
      </span>
    );
  }
  if (brand === 'custom') {
    return (
      <span className={className} data-provider-icon="custom" aria-hidden="true">
        <ShellIcon name="terminal" className="ui-icon" />
      </span>
    );
  }
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      data-provider-icon={brand}
    >
      {renderProviderMark(brand, uid)}
    </svg>
  );
}
