import { createRoot, type Root } from 'react-dom/client';
import '../styles/office-addin.css';
import { OfficeAddinApp } from './OfficeAddinApp';

export interface OfficeAddinHandle {
  dispose: () => void;
}

export function mountOfficeAddin(element: HTMLElement): OfficeAddinHandle {
  const root: Root = createRoot(element);
  root.render(<OfficeAddinApp />);
  return {
    dispose: () => root.unmount(),
  };
}
