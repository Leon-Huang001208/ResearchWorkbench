import { lazy } from 'react';
import { registerDomainExtension } from './DomainModuleShell';

const LazyAlphaPurifyPanel = lazy(() =>
  import('./AlphaPurifyPanel').then((mod) => ({ default: mod.AlphaPurifyPanel })),
);

let extensionsRegistered = false;

export function ensureVibeDomainExtensionsRegistered(): void {
  if (extensionsRegistered) return;
  extensionsRegistered = true;
  registerDomainExtension('strategy.alphapurify', LazyAlphaPurifyPanel);
}

ensureVibeDomainExtensionsRegistered();
