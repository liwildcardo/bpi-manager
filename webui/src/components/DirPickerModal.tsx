/**
 * Directory picker for the capture save path: a Modal that browses the
 * running-PC filesystem via GET /api/fs/dirs (backend lists directories only)
 * and reports the selected absolute path back to the caller.
 */

import { useCallback, useEffect, useState } from 'react';
import { Button, Modal, Space, Typography } from 'antd';
import { ApiError, apiGetDirRoots, apiListDir } from '../fleet-api';
import { useI18n } from '../i18n';

const { Text } = Typography;

/** Join a listed directory name onto its parent path (any separator style). */
function join(base: string, name: string): string {
  return /[\\/]$/.test(base) ? base + name : base + '/' + name;
}

export interface DirPickerBodyProps {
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

/** Presentational body of the picker (kept separate so it can be SSR-smoked). */
export function DirPickerBody({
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
        <Button onClick={onUp} disabled={path === null}>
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
        <Button type="primary" disabled={path === null} onClick={onSelect}>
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

export default function DirPickerModal({ open, onSelect, onCancel }: DirPickerModalProps) {
  const { t } = useI18n();
  const [view, setView] = useState<View>({ path: null, parent: null, roots: [], dirs: [] });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (path: string | null) => {
    setLoading(true);
    setError(null);
    try {
      if (path === null) {
        const { roots } = await apiGetDirRoots();
        setView({ path: null, parent: null, roots, dirs: [] });
      } else {
        const listing = await apiListDir(path);
        setView({ path: listing.path, parent: listing.parent, roots: [], dirs: listing.dirs });
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  // Opening always starts at the roots view.
  useEffect(() => {
    if (open) void load(null);
  }, [open, load]);

  return (
    <Modal open={open} title={t('cap_browse_title')} footer={null} onCancel={onCancel}>
      <DirPickerBody
        path={view.path}
        roots={view.roots}
        dirs={view.dirs}
        loading={loading}
        error={error}
        onEnter={(p) => void load(p)}
        onUp={() => void load(view.parent)}
        onSelect={() => {
          if (view.path !== null) onSelect(view.path);
        }}
        onCancel={onCancel}
      />
    </Modal>
  );
}
