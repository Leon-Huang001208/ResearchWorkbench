import type React from 'react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { notifyToast } from '../../components';
import { normalizeSegments, type ComposerSegment } from '../../FinGPTRichComposer';
import type { InlineTokenPayload } from '../../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../../workspace-types';
import type { LightboxImageState, Turn, WorkspaceFile } from '../fingpt-types';
import { isImageAttachment } from '../fingpt-helpers';
import type { PendingTurnImage } from './terminal-helpers';

export interface UseTerminalAttachmentsArgs {
  sessionId?: string;
  m2Enabled: boolean;
  enabled: boolean;
  local: boolean;
  messages: Turn[];
  activeInputs: WorkspaceFile[];
  attachments?: FinGPTWorkspaceProps['attachments'];
  upload: (files: File[]) => Promise<void>;
  run: (action: () => void | Promise<void>) => Promise<void>;
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
}

export function useTerminalAttachments({
  sessionId,
  m2Enabled,
  enabled,
  local,
  messages,
  activeInputs,
  attachments,
  upload,
  run,
  setComposerSegments,
}: UseTerminalAttachmentsArgs) {
  const [composerDragging, setComposerDragging] = useState(false);
  const [lightboxImage, setLightboxImage] = useState<LightboxImageState | null>(null);
  const [localImagePreviews, setLocalImagePreviews] = useState<Record<string, string>>({});
  const [pendingSentImagePaths, setPendingSentImagePaths] = useState<string[]>([]);
  const [pendingTurnImages, setPendingTurnImages] = useState<PendingTurnImage[]>([]);
  const [pendingInlineTokens, setPendingInlineTokens] = useState<InlineTokenPayload[]>([]);
  const syncedAttachmentKeysRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    setLocalImagePreviews({});
    setLightboxImage(null);
    setPendingSentImagePaths([]);
    setPendingTurnImages([]);
    syncedAttachmentKeysRef.current = new Set();
  }, [sessionId]);

  useEffect(() => {
    if (!lightboxImage || typeof window === 'undefined') return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        setLightboxImage(null);
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [lightboxImage]);

  const registerLocalImagePreviews = (files: File[]) => {
    if (typeof FileReader === 'undefined' || typeof Blob === 'undefined') return;
    for (const file of files) {
      if (!isImageAttachment(file.name, file.type)) continue;
      if (!(file instanceof Blob)) continue;
      const key = file.name || 'image.png';
      try {
        const reader = new FileReader();
        reader.onload = () => {
          if (
            typeof reader.result === 'string' &&
            /^data:image\/(?:png|jpe?g|webp|gif|bmp|avif);base64,/i.test(reader.result)
          ) {
            const dataUrl = reader.result;
            setLocalImagePreviews((prev) => (prev[key] === dataUrl ? prev : { ...prev, [key]: dataUrl }));
          }
        };
        reader.readAsDataURL(file);
      } catch {
        // Ignore synthetic non-Blob test objects
      }
    }
  };

  const sentImagePathSet = useMemo(() => {
    const set = new Set<string>(pendingSentImagePaths);
    for (const msg of messages) {
      if (msg.role !== 'user' || !Array.isArray(msg.inlineTokens)) continue;
      for (const tok of msg.inlineTokens) {
        if (tok.source_type === 'image_attachment') {
          const key = (tok.path || tok.id || '').trim();
          if (key) set.add(key);
        }
      }
    }
    return set;
  }, [messages, pendingSentImagePaths]);

  const imageActiveInputs = activeInputs.filter((f) => isImageAttachment(f.name, f.mimeType));
  const composerImageInputs = imageActiveInputs.filter((f) => !sentImagePathSet.has(f.path));
  const nonImageActiveInputs = activeInputs.filter((f) => !isImageAttachment(f.name, f.mimeType));
  const activeInputNameSet = new Set(activeInputs.map((f) => (f.name || '').trim().toLowerCase()).filter(Boolean));
  const imageAttachments = (attachments || []).filter(
    (a) => isImageAttachment(a.name) && !(m2Enabled && activeInputNameSet.has((a.name || '').trim().toLowerCase())),
  );
  const nonImageAttachments = (attachments || []).filter(
    (a) => !isImageAttachment(a.name) && !(m2Enabled && activeInputNameSet.has((a.name || '').trim().toLowerCase())),
  );

  const nonImageAttachmentSig = [
    ...nonImageActiveInputs.map((f) => `input:${f.path}:${f.title || f.name}`),
    ...nonImageAttachments.map((a) => `att:${a.id}:${a.name}`),
  ].join('|');

  useEffect(() => {
    const desired = new Map<string, InlineTokenPayload>();
    for (const f of nonImageActiveInputs) {
      const key = `input:${f.path}`;
      desired.set(key, {
        kind: 'file',
        id: f.path,
        path: f.path,
        label: f.title || f.name,
        source_type: 'attachment',
      });
    }
    for (const a of nonImageAttachments) {
      const key = `att:${a.id}`;
      desired.set(key, {
        kind: 'file',
        id: a.id,
        path: a.id,
        label: a.name,
        source_type: 'attachment',
      });
    }
    setComposerSegments((prev) => {
      const existingIds = new Set(
        prev.filter((s) => s.kind === 'file' && s.source_type === 'attachment').map((s) => s.path || s.id || ''),
      );
      const desiredIds = new Set(Array.from(desired.values(), (tok) => tok.path || tok.id || ''));
      let changed = false;
      const filtered = prev.filter((s) => {
        if (s.kind === 'file' && s.source_type === 'attachment') {
          const id = s.path || s.id || '';
          if (!desiredIds.has(id)) {
            changed = true;
            return false;
          }
        }
        return true;
      });
      const toAppend: ComposerSegment[] = [];
      for (const [key, tok] of desired.entries()) {
        const id = tok.path || tok.id || '';
        if (!existingIds.has(id) && !syncedAttachmentKeysRef.current.has(key)) {
          toAppend.push(tok, { kind: 'text', text: ' ' });
          syncedAttachmentKeysRef.current.add(key);
          changed = true;
        }
      }
      for (const oldKey of Array.from(syncedAttachmentKeysRef.current)) {
        if (!desired.has(oldKey)) syncedAttachmentKeysRef.current.delete(oldKey);
      }
      if (!changed) return prev;
      const merged = normalizeSegments([...filtered, ...toAppend]);
      if (merged.length > 0 && merged[0].kind === 'text' && !(merged[0].text || '').trim()) {
        merged.shift();
      }
      return merged;
    });
  }, [nonImageAttachmentSig]);

  const handleComposerDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setComposerDragging(false);
    if (!enabled || local) return;
    const files = Array.from(event.dataTransfer?.files || []);
    if (files.length) {
      registerLocalImagePreviews(files);
      void run(async () => {
        await upload(files);
        notifyToast(`已添加 ${files.length} 份材料`);
      });
    }
  };

  const handlePasteFiles = (pastedFiles: File[]) => {
    if (!enabled || local || !pastedFiles.length) return;
    registerLocalImagePreviews(pastedFiles);
    void run(async () => {
      await upload(pastedFiles);
      notifyToast(`已粘贴上传 ${pastedFiles.length} 份文件`);
    });
  };

  const removeLocalImagePreview = (name: string) => {
    setLocalImagePreviews((prev) => {
      if (!(name in prev)) return prev;
      const next = { ...prev };
      delete next[name];
      return next;
    });
  };

  const hasUploadedImages = composerImageInputs.length > 0 || imageAttachments.length > 0;

  return {
    composerDragging,
    setComposerDragging,
    lightboxImage,
    setLightboxImage,
    localImagePreviews,
    setPendingSentImagePaths,
    pendingTurnImages,
    setPendingTurnImages,
    pendingInlineTokens,
    setPendingInlineTokens,
    composerImageInputs,
    nonImageActiveInputs,
    imageAttachments,
    nonImageAttachments,
    hasUploadedImages,
    registerLocalImagePreviews,
    handleComposerDrop,
    handlePasteFiles,
    removeLocalImagePreview,
  };
}
