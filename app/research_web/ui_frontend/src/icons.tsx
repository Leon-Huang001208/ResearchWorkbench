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
      <circle cx="12" cy="5.5" r="2.5" />
      <circle cx="6" cy="17.5" r="2.25" />
      <circle cx="18" cy="17.5" r="2.25" />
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
  loaderDashed: (
    <circle cx="12" cy="12" r="8" strokeDasharray="4 4" />
  ),
  brain: (
    <>
      <path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z" />
      <path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z" />
      <path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4" />
      <path d="M17.599 6.5a3 3 0 0 0 .399-1.375" />
      <path d="M6.003 5.125A3 3 0 0 0 6.401 6.5" />
      <path d="M3.477 10.896a4 4 0 0 1 .585-.396" />
      <path d="M19.938 10.5a4 4 0 0 1 .585.396" />
      <path d="M6 18a4 4 0 0 1-1.967-.516" />
      <path d="M19.967 17.484A4 4 0 0 1 18 18" />
    </>
  ),
  hammer: (
    <>
      <path d="m15 12-8.373 8.373a1 1 0 1 1-3-3L12 9" />
      <path d="m18 15 4-4" />
      <path d="m21.5 11.5-1.914-1.914A2 2 0 0 1 19 8.172V7l-2.26-2.26a6 6 0 0 0-4.202-1.756L9 2.96l.92.82A6.18 6.18 0 0 1 12 8.4V10l2 2h1.172a2 2 0 0 1 1.414.586L18.5 14.5" />
    </>
  ),
  fileEdit: (
    <>
      <path d="M12 22h6a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v10" />
      <path d="M14 2v4a2 2 0 0 0 2 2h4" />
      <path d="M10.4 12.6a2 2 0 1 1 3 3L8 21l-4 1 1-4Z" />
    </>
  ),
  fileText: (
    <>
      <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
      <path d="M14 2v4a2 2 0 0 0 2 2h4" />
      <path d="M10 9H8M16 13H8M16 17H8" />
    </>
  ),
  fileDocx: (
    <>
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Z" />
      <path d="M14 3v5h5" />
      <path d="M8.5 11.75h4.5M8.5 14.75h7M8.5 17.75h5.5" />
    </>
  ),
  filePptx: (
    <>
      <rect x="3" y="4" width="18" height="12.5" rx="2" />
      <path d="M12 16.5v4M8.5 20.5h7" />
      <path d="M8 13v-2.25M12 13V8.25M16 13v-3.5" />
    </>
  ),
  fileXlsx: (
    <>
      <rect x="3.5" y="4" width="17" height="16" rx="2" />
      <path d="M3.5 9.5h17M3.5 14.75h17M9.5 9.5V20" />
    </>
  ),
  fileMd: (
    <>
      <path d="M3.5 16.5v-9l4 4.8 4-4.8v9" />
      <path d="M17.5 7.5v9m-3-3 3 3 3-3" />
    </>
  ),
  filePdf: (
    <>
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Z" />
      <path d="M14 3v5h5" />
      <path d="M8.5 13h7M8.5 16.5h4" />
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
  pencil: (
    <>
      <path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z" />
      <path d="m15 5 4 4" />
    </>
  ),
  alignLeft: <path d="M4 6h16M4 12h11M4 18h14" />,
  stop: <rect x="6" y="6" width="12" height="12" rx="2.5" fill="currentColor" stroke="none" />,
  playSolid: (
    <path
      d="M7.5 5.4c0-.95 1.05-1.53 1.86-1.02l10.2 6.6c.73.47.73 1.57 0 2.04l-10.2 6.6c-.81.51-1.86-.07-1.86-1.02V5.4Z"
      fill="currentColor"
      stroke="none"
    />
  ),
  stopCircle: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
    </>
  ),
  switchArrows: <path d="M16 4l4 4-4 4M4 8h16M8 20l-4-4 4-4M20 16H4" />,
  forward: (
    <>
      <path d="m14.5 7 5 5-5 5" />
      <path d="M4.5 17.5V16a4 4 0 0 1 4-4h11" />
    </>
  ),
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
      <path d="M12 6.5v14M12 6.5c-2.6-2-6.2-2.2-8.5-1.4v13.2c2.3-.8 5.9-.6 8.5 1.7 2.6-2.3 6.2-2.5 8.5-1.7V5.1c-2.3-.8-5.9-.6-8.5 1.4Z" />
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
  quote: (
    <>
      <path d="M16 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z" />
      <path d="M5 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z" />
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
  splitColumns: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M12 4v16" />
    </>
  ),
  close: <path d="m6 6 12 12M6 18 18 6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  arrow: <path d="M12 19V5m-6 6 6-6 6 6" />,
  chevron: <path d="m7 10 5 5 5-5" />,
  document: (
    <>
      <path d="M14 3.5H7A2.5 2.5 0 0 0 4.5 6v12A2.5 2.5 0 0 0 7 20.5h10a2.5 2.5 0 0 0 2.5-2.5V9l-5.5-5.5Z" />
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
      <path d="M12 3 4.5 6.2v5.4c0 4.6 3.2 8.7 7.5 9.9 4.3-1.2 7.5-5.3 7.5-9.9V6.2L12 3Z" />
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
  bookOpen: (
    <>
      <path d="M2 5.5A2.5 2.5 0 0 1 4.5 3H10a2.5 2.5 0 0 1 2 1 2.5 2.5 0 0 1 2-1h5.5A2.5 2.5 0 0 1 22 5.5V19a1.5 1.5 0 0 1-1.5 1.5H14a2.5 2.5 0 0 0-2 1 2.5 2.5 0 0 0-2-1H3.5A1.5 1.5 0 0 1 2 19V5.5Z" />
      <path d="M12 4v17.5" />
    </>
  ),
  zap: <path d="M13 2.5 4.5 13.5h6.5L10 21.5l9.5-11h-6.5L13 2.5Z" />,
};

export function cleanHarnessDisplayName(name?: string | null): string {
  const raw = String(name || '').trim();
  if (!raw) return '';
  return raw
    .replace(/\s*\((?:agy|dsh)\)(?=\s*(?:·|$))/gi, '')
    .replace(/\b(Codex|Gemini)\s+CLI(?=\s*(?:·|$))/gi, '$1')
    .trim();
}

export function hasShellIcon(name: string): boolean {
  return Object.hasOwn(ICON_ELEMENTS, name);
}

export function ShellIcon({ name, className = 'ui-icon' }: { name: string; className?: string }) {
  const glyph = hasShellIcon(name) ? ICON_ELEMENTS[name] : ICON_ELEMENTS.document;
  return (
    <svg
      className={className}
      data-icon={name}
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

function renderProviderMark(brand: ProviderBrandKey, uid: string): { viewBox: string; node: ReactNode } | null {
  switch (brand) {
    // OpenAI official 6-petal hexagonal knot (exact path from app/research_web/ui/assets/providers/openai.svg)
    case 'codex':
      return {
        viewBox: '0 0 24 24',
        node: (
          <path
            fill="currentColor"
            fillRule="evenodd"
            d="M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z"
          />
        ),
      };
    // Anthropic / Claude official sunburst in terracotta orange (#D97757, exact ProviderIcon-claude.svg path)
    case 'claude':
      return {
        viewBox: '1.468 1.492 97.064 97.064',
        node: (
          <path
            fill="#D97757"
            d="M25.7146 63.2153L41.4393 54.3917L41.7025 53.6226L41.4393 53.1976H40.6705L38.0394 53.0359L29.054 52.7929L21.2624 52.4691L13.7134 52.0644L11.8111 51.6594L10.0303 49.3118L10.2123 48.138L11.8111 47.0657L14.0981 47.2681L19.1574 47.6119L26.7467 48.138L32.2516 48.4618L40.4073 49.3118H41.7025L41.8846 48.7857L41.4393 48.4618L41.0955 48.138L33.243 42.8155L24.7432 37.1894L20.2909 33.9513L17.8824 32.3119L16.6684 30.774L16.1422 27.4147L18.328 25.0062L21.2624 25.2088L22.0112 25.4112L24.9861 27.6979L31.3407 32.616L39.6381 38.7273L40.8525 39.7391L41.3381 39.395L41.399 39.1523L40.8525 38.2415L36.3394 30.0858L31.5227 21.7883L29.3775 18.3478L28.811 16.2837C28.6087 15.4334 28.4669 14.7252 28.4669 13.8549L30.9563 10.4753L32.3321 10.0303L35.6515 10.4756L37.0479 11.6897L39.112 16.4052L42.4513 23.8327L47.6321 33.9313L49.15 36.9265L49.9594 39.6991L50.2632 40.5491H50.7894V40.0632L51.2141 34.3766L52.0035 27.3944L52.7726 18.4087L53.0358 15.8793L54.2905 12.8435L56.7795 11.2041L58.7224 12.135L60.3212 14.422L60.0986 15.899L59.1474 22.0718L57.2857 31.7458L56.0713 38.2218H56.7795L57.5892 37.4121L60.8677 33.061L66.3723 26.18L68.801 23.448L71.6342 20.4325L73.4556 18.9957H76.8962L79.4255 22.7601L78.2926 26.6456L74.7509 31.1384L71.8163 34.943L67.607 40.6097L64.9758 45.1431L65.2188 45.5072L65.8464 45.4466L75.358 43.4228L80.4984 42.4917L86.6304 41.4393L89.4033 42.7346L89.7065 44.0502L88.6135 46.7419L82.0566 48.3607L74.3662 49.8989L62.9118 52.6109L62.77 52.7121L62.9321 52.9144L68.0925 53.4L70.2987 53.5214H75.7021L85.7601 54.2702L88.3912 56.0108L89.9697 58.1358L89.7065 59.7545L85.6589 61.8189L80.1949 60.5236L67.4452 57.4881L63.0735 56.3952H62.4665V56.7596L66.1093 60.3213L72.7877 66.3523L81.1461 74.1236L81.5707 76.0462L80.4984 77.5638L79.3649 77.4021L72.0186 71.8772L69.1854 69.3879L62.77 63.9844H62.3453V64.5509L63.8223 66.7164L71.6342 78.4544L72.0389 82.0567L71.4725 83.2308L69.4487 83.939L67.2222 83.534L62.6485 77.1189L57.9333 69.8937L54.1284 63.4177L53.6631 63.6809L51.4167 87.8651L50.3644 89.0995L47.9356 90.0303L45.9121 88.4924L44.8392 86.0031L45.9118 81.0852L47.2071 74.6701L48.2594 69.5699L49.2106 63.2356L49.7773 61.131L49.7367 60.9892L49.2715 61.0498L44.4954 67.607L37.23 77.4224L31.4825 83.5746L30.1063 84.1211L27.7181 82.8864L27.9408 80.6805L29.2763 78.7177L37.2297 68.5988L42.026 62.3248L45.1227 58.7025L45.1024 58.176H44.9204L23.7917 71.8975L20.0274 72.3831L18.4083 70.8655L18.6106 68.3761L19.3798 67.5664L25.7343 63.195L25.7146 63.2153Z"
          />
        ),
      };
    // Google Antigravity official sculpted A-arch path (ProviderIcon-antigravity.svg) with 4-color official gradient
    case 'antigravity': {
      const clipId = `${uid}-agy-clip`;
      const baseId = `${uid}-agy-base`;
      const greenId = `${uid}-agy-green`;
      const redId = `${uid}-agy-red`;
      const blueId = `${uid}-agy-blue`;
      const archPath =
        'M85.2843 88.0301C90.1329 91.6664 97.4057 89.2422 90.7389 82.5755C70.7389 63.1816 74.9813 9.84827 50.1329 9.84827C25.2843 9.84827 29.5267 63.1816 9.52673 82.5755C2.25402 89.8483 10.1328 91.6664 14.9813 88.0301C33.7692 75.3028 32.5571 52.8786 50.1329 52.8786C67.7086 52.8786 66.4965 75.3028 85.2843 88.0301Z';
      return {
        viewBox: '0.617 0.446 98.766 98.766',
        node: (
          <>
            <defs>
              <clipPath id={clipId}>
                <path d={archPath} />
              </clipPath>
              <linearGradient id={baseId} x1="50" y1="10" x2="50" y2="90" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#FBBC05" />
                <stop offset="50%" stopColor="#4285F4" />
                <stop offset="100%" stopColor="#4285F4" />
              </linearGradient>
              <radialGradient id={greenId} cx="32" cy="36" r="32" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#34A853" />
                <stop offset="65%" stopColor="#34A853" stopOpacity="0.68" />
                <stop offset="100%" stopColor="#34A853" stopOpacity="0" />
              </radialGradient>
              <radialGradient id={redId} cx="68" cy="28" r="32" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#EA4335" />
                <stop offset="68%" stopColor="#EA4335" stopOpacity="0.74" />
                <stop offset="100%" stopColor="#EA4335" stopOpacity="0" />
              </radialGradient>
              <radialGradient id={blueId} cx="50" cy="64" r="38" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#4285F4" />
                <stop offset="62%" stopColor="#4285F4" stopOpacity="0.82" />
                <stop offset="100%" stopColor="#4285F4" stopOpacity="0" />
              </radialGradient>
            </defs>
            <g clipPath={`url(#${clipId})`}>
              <rect x="0" y="0" width="100" height="100" fill={`url(#${baseId})`} />
              <rect x="0" y="0" width="100" height="100" fill={`url(#${greenId})`} />
              <rect x="0" y="0" width="100" height="100" fill={`url(#${redId})`} />
              <rect x="0" y="0" width="100" height="100" fill={`url(#${blueId})`} />
            </g>
          </>
        ),
      };
    }
    // DeepSeek official whale mark (exact path from app/research_web/ui/assets/providers/deepseek.svg)
    case 'deepseek':
      return {
        viewBox: '0 0 24 24',
        node: (
          <path
            fill="#4D6BFE"
            d="M23.748 4.482c-.254-.124-.364.113-.512.234-.051.039-.094.09-.137.136-.372.397-.806.657-1.373.626-.829-.046-1.537.214-2.163.848-.133-.782-.575-1.248-1.247-1.548-.352-.156-.708-.311-.955-.65-.172-.241-.219-.51-.305-.774-.055-.16-.11-.323-.293-.35-.2-.031-.278.136-.356.276-.313.572-.434 1.202-.422 1.84.027 1.436.633 2.58 1.838 3.393.137.093.172.187.129.323-.082.28-.18.552-.266.833-.055.179-.137.217-.329.14a5.526 5.526 0 01-1.736-1.18c-.857-.828-1.631-1.742-2.597-2.458a11.365 11.365 0 00-.689-.471c-.985-.957.13-1.743.388-1.836.27-.098.093-.432-.779-.428-.872.004-1.67.295-2.687.684a3.055 3.055 0 01-.465.137 9.597 9.597 0 00-2.883-.102c-1.885.21-3.39 1.102-4.497 2.623C.082 8.606-.231 10.684.152 12.85c.403 2.284 1.569 4.175 3.36 5.653 1.858 1.533 3.997 2.284 6.438 2.14 1.482-.085 3.133-.284 4.994-1.86.47.234.962.327 1.78.397.63.059 1.236-.03 1.705-.128.735-.156.684-.837.419-.961-2.155-1.004-1.682-.595-2.113-.926 1.096-1.296 2.746-2.642 3.392-7.003.05-.347.007-.565 0-.845-.004-.17.035-.237.23-.256a4.173 4.173 0 001.545-.475c1.396-.763 1.96-2.015 2.093-3.517.02-.23-.004-.467-.247-.588zM11.581 18c-2.089-1.642-3.102-2.183-3.52-2.16-.392.024-.321.471-.235.763.09.288.207.486.371.739.114.167.192.416-.113.603-.673.416-1.842-.14-1.897-.167-1.361-.802-2.5-1.86-3.301-3.307-.774-1.393-1.224-2.887-1.298-4.482-.02-.386.093-.522.477-.592a4.696 4.696 0 011.529-.039c2.132.312 3.946 1.265 5.468 2.774.868.86 1.525 1.887 2.202 2.891.72 1.066 1.494 2.082 2.48 2.914.348.292.625.514.891.677-.802.09-2.14.11-3.054-.614zm1-6.44a.306.306 0 01.415-.287.302.302 0 01.2.288.306.306 0 01-.31.307.303.303 0 01-.304-.308zm3.11 1.596c-.2.081-.399.151-.59.16a1.245 1.245 0 01-.798-.254c-.274-.23-.47-.358-.552-.758a1.73 1.73 0 01.016-.588c.07-.327-.008-.537-.239-.727-.187-.156-.426-.199-.688-.199a.559.559 0 01-.254-.078c-.11-.054-.2-.19-.114-.358.028-.054.16-.186.192-.21.356-.202.767-.136 1.146.016.352.144.618.408 1.001.782.391.451.462.576.685.914.176.265.336.537.445.848.067.195-.019.354-.25.452z"
          />
        ),
      };
    // OpenCode official nested geometric monogram (exact ProviderIcon-opencode.svg path)
    case 'opencode':
      return {
        viewBox: '3.132 3.132 93.736 93.736',
        node: (
          <path
            fill="currentColor"
            fillRule="evenodd"
            clipRule="evenodd"
            d="M80 88H20V12H80V88ZM35 27H65V72H35V27Z"
          />
        ),
      };
    // OpenClaw official red lobster with cyan eyes (exact static frame from openclaw control-ui/favicon.svg)
    case 'openclaw': {
      const lobsterId = `${uid}-lobster`;
      return {
        viewBox: '0 0 120 120',
        node: (
          <>
            <defs>
              <linearGradient id={lobsterId} x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#ff4d4d" />
                <stop offset="100%" stopColor="#991b1b" />
              </linearGradient>
            </defs>
            <path
              d="M60 10 C30 10 15 35 15 55 C15 75 30 95 45 100 L45 110 L55 110 L55 100 C55 100 60 102 65 100 L65 110 L75 110 L75 100 C90 95 105 75 105 55 C105 35 90 10 60 10Z"
              fill={`url(#${lobsterId})`}
            />
            <path
              d="M20 45 C5 40 0 50 5 60 C10 70 20 65 25 55 C28 48 25 45 20 45Z"
              fill={`url(#${lobsterId})`}
            />
            <path
              d="M100 45 C115 40 120 50 115 60 C110 70 100 65 95 55 C92 48 95 45 100 45Z"
              fill={`url(#${lobsterId})`}
            />
            <path d="M45 15 Q35 5 30 8" stroke="#ff4d4d" strokeWidth="3" strokeLinecap="round" />
            <path d="M75 15 Q85 5 90 8" stroke="#ff4d4d" strokeWidth="3" strokeLinecap="round" />
            <circle cx="45" cy="35" r="6" fill="#050810" />
            <circle cx="75" cy="35" r="6" fill="#050810" />
            <circle cx="46" cy="34" r="2.5" fill="#00e5cc" />
            <circle cx="76" cy="34" r="2.5" fill="#00e5cc" />
          </>
        ),
      };
    }
    // Hermes official winged feather mark in warm amber/gold (#F59E0B -> #D97706)
    case 'hermes': {
      const hermesId = `${uid}-hermes`;
      return {
        viewBox: '0 0 24 24',
        node: (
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
        ),
      };
    }
    // Ollama official llama vector (exact ProviderIcon-ollama.svg paths, adapts cleanly via currentColor)
    case 'ollama':
      return {
        viewBox: '-17.114 -16.586 273.173 273.173',
        node: (
          <>
            <path
              fill="currentColor"
              d="M178.46 4.35561C184.336 17.4008 185.708 34.691 181.282 48.9317C173.371 46.2895 166.112 44.2644 157.689 43.6987C157.683 31.339 159.916 19.3337 165.062 8.06984C167.606 2.50202 174.409 -4.63787 178.46 4.35561Z"
            />
            <path
              fill="currentColor"
              d="M71.0775 3.03524C78.6788 14.9096 81.1013 29.9224 81.5422 43.7049C76.2668 44.1323 73.3195 44.3426 68.1429 45.475C64.2552 46.5137 61.5822 47.5774 57.9607 49.1793C53.4513 36.0203 54.6527 19.0144 59.7519 6.05038C61.7817 0.89087 67.2534 -2.93785 71.0775 3.03524Z"
            />
            <path
              fill="currentColor"
              fillRule="evenodd"
              clipRule="evenodd"
              d="M118.468 34.9089C133.047 34.4971 143.909 40.9545 152.475 52.3242C155.36 52.3174 158.114 52.3188 161.007 52.5342C192.594 54.8898 214.339 87.9185 202.9 117.705C201.118 122.346 199.259 125.395 196.558 129.482C199.777 134.285 202.183 139.586 203.679 145.17C207.471 158.991 206.629 172.355 201.064 185.655C200.363 187.326 198.819 189.956 197.538 192.138C197.083 192.912 196.662 193.629 196.323 194.228C196.657 194.972 197.06 195.734 197.461 196.493L197.461 196.494C197.746 197.034 198.031 197.572 198.29 198.103C204.271 210.316 207.346 226.522 204.209 240L34.8319 239.986C31.6644 223.366 34.9109 209.011 42.7579 194.305C41.608 192.023 40.6474 190.29 39.815 188.789C37.4308 184.489 36.0988 182.087 34.3839 174.119C30.992 158.767 33.8942 142.702 42.4428 129.502C36.7922 120.354 33.0087 112.387 33.0115 101.22C33.1229 88.2256 38.3544 75.798 47.5731 66.6286C58.8619 55.3546 71.1566 52.3046 86.5175 52.3527C95.0381 41.0683 104.069 35.6943 118.468 34.9089ZM178.913 103.272C180.049 108.491 176.742 113.643 171.523 114.795C166.275 115.956 161.084 112.633 159.942 107.387C158.802 102.142 162.146 96.9687 167.4 95.8482C172.631 94.7331 177.777 98.0525 178.913 103.272ZM78.993 103.057C80.2302 108.169 77.1438 113.332 72.0506 114.668C68.6649 115.557 65.0631 114.546 62.6329 112.031C60.2028 109.514 59.324 105.883 60.3354 102.535C61.3467 99.188 64.09 96.6478 67.5082 95.8941C72.6505 94.7597 77.7561 97.9438 78.993 103.057ZM147.427 104.182C140.194 98.1187 130.52 94.6173 120.041 94.6173C109.572 94.6173 99.6973 98.1075 92.2183 104.115C84.8512 110.032 80.3951 117.975 80.3951 125.884C80.3951 133.882 84.269 141.265 91.177 146.523C98.1411 151.836 107.792 154.734 119.089 154.734C129.748 154.734 139.052 152.698 145.993 148.503C154.133 143.558 158.679 135.817 158.679 125.884C158.679 117.997 154.48 110.077 147.427 104.182Z"
            />
            <path
              fill="currentColor"
              fillRule="evenodd"
              clipRule="evenodd"
              d="M120.041 104.64C112.273 104.573 104.712 107.136 98.5889 111.912C93.4275 116.051 90.5053 121.252 90.5053 125.895C90.5053 130.683 92.8565 135.168 97.3349 138.58C102.429 142.462 109.919 144.711 119.089 144.711C128.035 144.711 135.581 143.066 140.72 139.945C145.904 136.813 148.557 132.271 148.557 125.884C148.557 121.152 145.803 115.928 140.91 111.833C135.491 107.303 128.147 104.64 120.041 104.64ZM127.497 118.221L127.453 118.176C126.793 117.385 125.85 116.883 124.826 116.777C123.801 116.67 122.775 116.967 121.966 117.606L119.503 119.552L117.096 117.628C116.285 116.976 115.249 116.67 114.213 116.777C113.178 116.884 112.226 117.395 111.565 118.198C111.241 118.596 110.999 119.053 110.853 119.544C110.707 120.036 110.659 120.551 110.714 121.06C110.768 121.57 110.922 122.064 111.168 122.513C111.414 122.963 111.747 123.359 112.147 123.68L115.182 126.119V131.264C115.188 132.375 115.634 133.438 116.423 134.22C117.212 135.002 118.28 135.44 119.391 135.437C120.503 135.44 121.57 135.002 122.36 134.22C123.149 133.438 123.595 132.375 123.601 131.264V126.275L126.87 123.702C128.561 122.36 128.841 119.91 127.497 118.221Z"
            />
          </>
        ),
      };
    // WorkBuddy official emerald-teal cat-eared buddy emblem (matches WorkBuddy.app icon.icns)
    case 'workbuddy': {
      const wbBgId = `${uid}-wb-bg`;
      return {
        viewBox: '0 0 24 24',
        node: (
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
        ),
      };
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
  const mark = renderProviderMark(brand, uid);
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox={mark?.viewBox || '0 0 24 24'}
      fill="none"
      aria-hidden="true"
      data-provider-icon={brand}
    >
      {mark?.node}
    </svg>
  );
}
