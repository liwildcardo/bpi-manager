/**
 * Directory picker for the capture save path: a Modal that browses the
 * running-PC filesystem via GET /api/fs/dirs (backend lists directories only)
 * and reports the selected absolute path back to the caller.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Modal, Space, Typography } from 'antd';
import { ApiError, apiGetDirRoots, apiListDir } from '../fleet-api';
import { useI18n } from '../i18n';

const { Text } = Typography;

/** Join a listed directory name onto its parent path (any separator style). */
function join(base: string, name: string): string {
  return /[\\/]$/.test(base) ? base + name : base + '/' + name;
}

interface DirPickerBodyProps {
  path: string | null; // null = roots view (This PC)
  roots: string[];
  dirs: string[];
  loading: boolean;
  error: string | null;
  onEnter: (path: string) => void;
  onUp: () => void;
  onSelect: () => void;
  onCancel: () => void;
}

/** Presentational body of the picker (internal to the modal). */
function DirPickerBody({
  path,
  roots,
  dirs,
  loading,
  error,
  onEnter,
  onUp,
  onSelect,
  onCancel,
}: DirPickerBodyProps) {
  const { t } = useI18n();
  const rows = path === null ? roots : dirs;
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap style={{ width: '100%' }}>
        <Button onClick={onUp} disabled={loading || path === null}>
          {t('cap_browse_up')}
        </Button>
        <Text className="mono" type="secondary">
          {path === null ? t('cap_browse_roots') : path}
        </Text>
      </Space>
      {loading ? (
        <Text type="secondary">{t('cap_browse_loading')}</Text>
      ) : error ? (
        <Text type="danger">{t('cap_browse_load_failed', { error })}</Text>
      ) : rows.length === 0 ? (
        <Text type="secondary">{t('cap_browse_empty')}</Text>
      ) : (
        <Space direction="vertical" size={4} style={{ width: '100%' }}>
          {rows.map((name) => (
            <Button
              key={name}
              type="text"
              block
              className="mono"
              style={{ textAlign: 'left' }}
              onClick={() => onEnter(path === null ? name : join(path, name))}
            >
              {name}
            </Button>
          ))}
        </Space>
      )}
      <Space>
        <Button type="primary" disabled={loading || error !== null || path === null} onClick={onSelect}>
          {t('cap_browse_select')}
        </Button>
        <Button onClick={onCancel}>{t('cap_browse_cancel')}</Button>
      </Space>
    </Space>
  );
}

interface DirPickerModalProps {
  open: boolean;
  onSelect: (path: string) => void;
  onCancel: () => void;
}

interface View {
  path: string | null;
  parent: string | null;
  roots: string[];
  dirs: string[];
}

const emptyView: View = { path: null, parent: null, roots: [], dirs: [] };

export default function DirPickerModal({ open, onSelect, onCancel }: DirPickerModalProps) {
  const { t } = useI18n();
  const [view, setView] = useState<View>(emptyView);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestRef = useRef(0);

  const load = useCallback(async (path: string | null) => {
    const request = ++requestRef.current;
    setLoading(true);
    setError(null);
    try {
      const next = path === null
        ? { ...emptyView, ...(await apiGetDirRoots()) }
        : { ...emptyView, ...(await apiListDir(path)) };
      if (request === requestRef.current) setView(next);
    } catch (e) {
      if (request === requestRef.current) setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      if (request === requestRef.current) setLoading(false);
    }
  }, []);

  // Opening always starts at the roots view.
  useEffect(() => {
    if (!open) return;
    setView(emptyView);
    void load(null);
    return () => { requestRef.current += 1; };
  }, [open, load]);

  const close = () => {
    requestRef.current += 1;
    onCancel();
  };

  return (
    <Modal open={open} title={t('cap_browse_title')} footer={null} onCancel={close}>
      <DirPickerBody
        path={view.path}
        roots={view.roots}
        dirs={view.dirs}
        loading={loading}
        error={error}
        onEnter={(p) => void load(p)}
        onUp={() => void load(view.parent)}
        onSelect={() => {
          if (!loading && error === null && view.path !== null) onSelect(view.path);
        }}
        onCancel={close}
      />
    </Modal>
  );
}
