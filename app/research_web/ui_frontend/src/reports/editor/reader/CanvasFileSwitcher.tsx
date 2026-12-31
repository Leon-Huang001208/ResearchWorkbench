import { useEffect, useMemo, useRef, useState } from 'react';
import { ShellIcon } from '../../../icons';
import { fileFormatMeta, isSpreadsheetFilename } from './reader-types';

export function CanvasFileSwitcher({
  filenames,
  activeFilename,
  onSelect,
}: {
  filenames: string[];
  activeFilename: string;
  onSelect: (name: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const wrapRef = useRef<HTMLDivElement>(null);
  const allFiles = useMemo(
    () => (filenames.length ? filenames : [activeFilename].filter(Boolean)),
    [filenames, activeFilename],
  );
  const activeFmt = fileFormatMeta(activeFilename || allFiles[0] || '');

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(ev.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? allFiles.filter((n) => n.toLowerCase().includes(q)) : allFiles;
  }, [allFiles, query]);

  const primaryFiles = useMemo(() => filtered.filter((n) => !isSpreadsheetFilename(n)), [filtered]);
  const supportingFiles = useMemo(() => filtered.filter((n) => isSpreadsheetFilename(n)), [filtered]);

  if (allFiles.length <= 1) {
    return (
      <div className="rwb-reader-file-switcher" data-canvas-file-switcher="">
        <span className="rwb-reader-file-switcher-static">
          <span className={`rwb-rd-fmt-icon is-${activeFmt.tone}`} aria-hidden="true">
            <ShellIcon name={activeFmt.icon} />
          </span>
          <span className="rwb-ellipsis">{activeFilename || allFiles[0]}</span>
        </span>
      </div>
    );
  }

  return (
    <div className="rwb-reader-file-switcher" ref={wrapRef} data-canvas-file-switcher="">
      <button
        type="button"
        className="rwb-reader-file-switcher-btn"
        aria-expanded={open}
        aria-haspopup="listbox"
        data-canvas-file-trigger=""
        onClick={() => {
          const next = !open;
          setOpen(next);
          if (next) setQuery('');
        }}
      >
        <span className={`rwb-rd-fmt-icon is-${activeFmt.tone}`} aria-hidden="true">
          <ShellIcon name={activeFmt.icon} />
        </span>
        <span className="rwb-ellipsis">{activeFilename}</span>
        <ShellIcon name="chevronDown" />
      </button>

      {open && (
        <div className="rwb-re-popover rwb-re-file-popover" role="listbox" data-canvas-file-popover="">
          {allFiles.length > 4 && (
            <div className="rwb-re-popover-search">
              <ShellIcon name="search" />
              <input
                type="search"
                autoFocus
                placeholder="筛选文件或底稿…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
          )}
          <div className="rwb-re-popover-list">
            {primaryFiles.length > 0 && (
              <>
                <div className="rwb-re-popover-group">主成稿</div>
                {primaryFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      role="option"
                      aria-selected={name === activeFilename}
                      className={`rwb-re-popover-item${name === activeFilename ? ' is-active' : ''}`}
                      onClick={() => {
                        setOpen(false);
                        onSelect(name);
                      }}
                    >
                      <span className="rwb-re-popover-item-main">
                        <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                          <ShellIcon name={fmt.icon} />
                        </span>
                        <span className="rwb-ellipsis">{name}</span>
                      </span>
                      {name === activeFilename && <ShellIcon name="check" />}
                    </button>
                  );
                })}
              </>
            )}
            {supportingFiles.length > 0 && (
              <>
                <div className="rwb-re-popover-group">配套底稿（{supportingFiles.length}）</div>
                {supportingFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      role="option"
                      aria-selected={name === activeFilename}
                      className={`rwb-re-popover-item${name === activeFilename ? ' is-active' : ''}`}
                      onClick={() => {
                        setOpen(false);
                        onSelect(name);
                      }}
                    >
                      <span className="rwb-re-popover-item-main">
                        <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                          <ShellIcon name={fmt.icon} />
                        </span>
                        <span className="rwb-ellipsis">{name}</span>
                      </span>
                      {name === activeFilename && <ShellIcon name="check" />}
                    </button>
                  );
                })}
              </>
            )}
            {filtered.length === 0 && <div className="rwb-re-popover-empty">无匹配文件</div>}
          </div>
        </div>
      )}
    </div>
  );
}
