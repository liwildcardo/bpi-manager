/**
 * Devices page: the managed-router inventory.
 *
 *   - table: lamp / host / name / client count / online / actions
 *     (details · test connection · edit · disconnect · solo · remove);
 *   - clicking a row (or 详情) expands the per-device `DeviceDetail` row —
 *     system info, temperatures, fan, LAN IP and APK install. Above 200 devices
 *     the table switches to AntD's virtual body (spec §5.8; expandable rows are
 *     incompatible with virtual), and the same detail opens in a Drawer;
 *   - ＋添加路由器 / 编辑 share one modal (host, username defaulting to root,
 *     password, name) with a 测试连接 button backed by `apiTestConnection`;
 *   - 移除 first asks for confirmation with the destructive cleanup warning and
 *     only then runs `apiRemoveDevice`; a failed cleanup keeps the record and
 *     surfaces the error both as a toast and as a dismissible page banner.
 *
 * Credentials only ever travel browser → backend on add/edit/test. The stored
 * password is never returned by the API, so testing an existing row asks for
 * the password again in the test modal instead of reading it back.
 *
 * Edit/test prefill comes from the canonical inventory record
 * (`GET /api/devices`), never from `fleet.devices[].username`: that field is
 * the live session snapshot, which is empty before the first connect and may
 * still hold the old login name after an edit. Edit Save sends only the
 * fields the user actually changed, so an untouched username can never
 * overwrite the stored credential.
 */

import { useEffect, useRef, useState } from 'react';
import {
  Alert,
  App as AntdApp,
  Button,
  Drawer,
  Input,
  Modal,
  Table,
  type TableProps,
} from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import {
  ApiError,
  apiAddDevice,
  apiDisconnect,
  apiListDevices,
  apiRemoveDevice,
  apiTestConnection,
  apiUpdateDevice,
  type DeviceRecord,
  type DeviceState,
  type UpdateDeviceInput,
} from '../fleet-api';
import { useFleet } from '../fleet-context';
import { useI18n } from '../i18n';
import { useTableWidth } from '../use-table-width';
import StatusChip from './StatusChip';
import DeviceDetail from './DeviceDetail';

type FormMode = 'add' | 'edit' | 'test';

/** Above this many inventory rows the table switches to AntD's virtual body. */
const VIRTUAL_THRESHOLD = 200;
/** Minimum column widths used in virtual mode (the host/name columns grow with
 *  the wrapper; every column needs a numeric width and the sum must equal the
 *  numeric scroll.x). */
const VIRTUAL_COL_WIDTHS = {
  lamp: 58,
  host: 200,
  name: 200,
  clients: 96,
  online: 118,
  actions: 420,
} as const;
const VIRTUAL_TABLE_X =
  VIRTUAL_COL_WIDTHS.lamp +
  VIRTUAL_COL_WIDTHS.host +
  VIRTUAL_COL_WIDTHS.name +
  VIRTUAL_COL_WIDTHS.clients +
  VIRTUAL_COL_WIDTHS.online +
  VIRTUAL_COL_WIDTHS.actions;
/** Fixed columns that do not flex in virtual mode. */
const VIRTUAL_FIXED_WIDTH =
  VIRTUAL_COL_WIDTHS.lamp +
  VIRTUAL_COL_WIDTHS.clients +
  VIRTUAL_COL_WIDTHS.online +
  VIRTUAL_COL_WIDTHS.actions;

interface FormState {
  mode: FormMode;
  /** Canonical inventory row (from GET /api/devices), never the session snapshot. */
  record: DeviceRecord | null;
}

function targetLabel(device: { name?: string; host: string }): string {
  return device.name ? `${device.name} (${device.host})` : device.host;
}

function indexRecords(list: DeviceRecord[]): Record<string, DeviceRecord> {
  const out: Record<string, DeviceRecord> = {};
  for (const rec of list) out[rec.id] = rec;
  return out;
}

function lampFor(device: DeviceState, simRunning: boolean): 'on' | 'sim' | 'off' {
  if (!(device.online || device.connected)) return 'off';
  return simRunning && device.connected ? 'sim' : 'on';
}

// ────────────────────────────── Add / edit / test modal ──

interface DeviceFormModalProps {
  mode: FormMode;
  record: DeviceRecord | null;
  onClose: () => void;
  /** Cache the saved inventory row, then re-fetch fleet state. */
  onSaved: (record?: DeviceRecord) => Promise<void>;
}

function DeviceFormModal({ mode, record, onClose, onSaved }: DeviceFormModalProps): JSX.Element {
  const { t } = useI18n();
  const { message } = AntdApp.useApp();

  const [host, setHost] = useState(mode === 'add' ? '' : (record?.host ?? ''));
  const [username, setUsername] = useState(
    mode === 'add' ? 'root' : (record?.username ?? '')
  );
  const [password, setPassword] = useState('');
  const [name, setName] = useState(mode === 'add' ? '' : (record?.name ?? ''));
  const [busy, setBusy] = useState<'test' | 'save' | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ ok: boolean; text: string } | null>(null);

  const clearFeedback = () => {
    setFormError(null);
    setTestResult(null);
  };

  const readForm = (): { host: string; username: string } | null => {
    const cleanHost = host.trim();
    if (!cleanHost) {
      setFormError(t('dev_host_required'));
      setTestResult(null);
      return null;
    }
    const cleanUsername = username.trim();
    if (!cleanUsername) {
      // Never silently turn an emptied field into "root": on an existing
      // non-root device that would silently rewrite the stored credential.
      setFormError(t('dev_username_required'));
      setTestResult(null);
      return null;
    }
    return { host: cleanHost, username: cleanUsername };
  };

  const handleTest = async () => {
    if (busy) return;
    const target = readForm();
    if (!target) return;
    setBusy('test');
    setFormError(null);
    setTestResult(null);
    try {
      const job = await apiTestConnection({
        host: target.host,
        username: target.username,
        password,
      });
      const result: unknown = job.result;
      const radios =
        result && typeof result === 'object' && 'radios' in result
          ? (result as { radios?: unknown }).radios
          : undefined;
      const text = t('dev_test_ok', { count: typeof radios === 'number' ? radios : 0 });
      setTestResult({ ok: true, text });
      message.success(text, 5);
    } catch (e) {
      const detail = e instanceof ApiError ? e.message : String(e);
      const text = t('dev_test_failed', { error: detail });
      setTestResult({ ok: false, text });
      message.error(text, 8);
    } finally {
      setBusy(null);
    }
  };

  const handleSave = async () => {
    if (busy || mode === 'test') return;
    const target = readForm();
    if (!target) return;
    setBusy('save');
    setFormError(null);
    try {
      if (mode === 'add') {
        const rec = await apiAddDevice({
          host: target.host,
          username: target.username,
          password,
          name: name.trim(),
        });
        message.success(t('dev_add_ok', { host: rec.host || target.host }), 5);
        await onSaved(rec);
      } else if (record) {
        // Diff against the canonical record: only fields the user actually
        // changed are PATCHed. An untouched (or prefilled) username is never
        // sent, so a session-snapshot mismatch cannot corrupt the inventory.
        const cleanName = name.trim();
        const changes: UpdateDeviceInput = {};
        if (target.host !== record.host) changes.host = target.host;
        if (target.username !== record.username) changes.username = target.username;
        if (cleanName !== record.name) changes.name = cleanName;
        // Optional on edit: only send the password when a new one was typed.
        if (password) changes.password = password;
        if (Object.keys(changes).length === 0) {
          // Nothing to save (e.g. user pressed Save without editing).
          onClose();
          return;
        }
        const rec = await apiUpdateDevice(record.id, changes);
        message.success(t('dev_edit_ok', { host: rec.host || target.host }), 5);
        await onSaved(rec);
      }
      onClose();
    } catch (e) {
      const detail = e instanceof ApiError ? e.message : String(e);
      const text = t(mode === 'add' ? 'dev_add_failed' : 'dev_edit_failed', { error: detail });
      setFormError(text);
      message.error(text, 8);
    } finally {
      setBusy(null);
    }
  };

  let title: string;
  if (mode === 'add') title = t('dev_add_title');
  else if (mode === 'edit') title = t('dev_edit_title');
  else title = t('dev_test_title');

  const footer = (
    <div className="devmodal__footer">
      <Button onClick={onClose} disabled={busy !== null}>
        {t('cancel')}
      </Button>
      {mode !== 'edit' ? (
        <Button
          type={mode === 'test' ? 'primary' : 'default'}
          onClick={() => void handleTest()}
          loading={busy === 'test'}
          disabled={busy === 'save'}
          data-modal-action="test"
        >
          {busy === 'test' ? t('dev_testing') : t('dev_test')}
        </Button>
      ) : null}
      {mode !== 'test' ? (
        <Button
          type="primary"
          onClick={() => void handleSave()}
          loading={busy === 'save'}
          disabled={busy === 'test'}
          data-modal-action="save"
        >
          {busy === 'save' ? t('dev_saving') : t('dev_save')}
        </Button>
      ) : null}
    </div>
  );

  return (
    <Modal
      open
      title={title}
      onCancel={() => {
        if (busy === null) onClose();
      }}
      footer={footer}
      width={500}
      centered
      maskClosable={busy === null}
      keyboard={busy === null}
      closable={busy === null}
    >
      <div className="devmodal" data-device-modal={mode}>
        {mode === 'test' ? <p className="devmodal__hint">{t('dev_test_password_hint')}</p> : null}

        {formError ? (
          <Alert type="error" showIcon message={formError} data-form-error="1" />
        ) : null}
        {testResult ? (
          <Alert
            type={testResult.ok ? 'success' : 'error'}
            showIcon
            message={testResult.text}
            data-test-result={testResult.ok ? 'ok' : 'error'}
          />
        ) : null}

        <label className="devmodal__field" htmlFor="devmodal-host">
          <span className="devmodal__label">{t('dev_host')}</span>
          <Input
            id="devmodal-host"
            value={host}
            onChange={(e) => {
              setHost(e.target.value);
              clearFeedback();
            }}
            placeholder={t('dev_host_placeholder')}
            autoComplete="off"
            spellCheck={false}
            autoFocus={mode === 'add'}
            disabled={busy !== null}
          />
        </label>

        <div className={mode === 'test' ? 'devmodal__row devmodal__row--single' : 'devmodal__row'}>
          <label className="devmodal__field" htmlFor="devmodal-username">
            <span className="devmodal__label">{t('dev_username')}</span>
            <Input
              id="devmodal-username"
              value={username}
              onChange={(e) => {
                setUsername(e.target.value);
                clearFeedback();
              }}
              placeholder="root"
              autoComplete="off"
              spellCheck={false}
              disabled={busy !== null}
            />
          </label>
          {mode !== 'test' ? (
            <label className="devmodal__field" htmlFor="devmodal-name">
              <span className="devmodal__label">{t('dev_name_optional')}</span>
              <Input
                id="devmodal-name"
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  clearFeedback();
                }}
                placeholder={t('dev_name_placeholder')}
                autoComplete="off"
                disabled={busy !== null}
              />
            </label>
          ) : null}
        </div>

        <label className="devmodal__field" htmlFor="devmodal-password">
          <span className="devmodal__label">{t('dev_password')}</span>
          <Input.Password
            id="devmodal-password"
            value={password}
            onChange={(e) => {
              setPassword(e.target.value);
              clearFeedback();
            }}
            placeholder={mode === 'edit' ? t('dev_password_keep') : undefined}
            autoComplete="new-password"
            autoFocus={mode === 'test'}
            disabled={busy !== null}
          />
        </label>
        {mode === 'add' ? <p className="devmodal__hint">{t('dev_password_hint')}</p> : null}
        {mode === 'edit' ? (
          <>
            <p className="devmodal__hint">{t('dev_password_keep')}</p>
            <p className="devmodal__hint">{t('dev_edit_hint')}</p>
          </>
        ) : null}
      </div>
    </Modal>
  );
}

// ────────────────────────────── Devices page ──

export default function DevicesTab(): JSX.Element {
  const { t } = useI18n();
  const { fleet, scope, solo, clientCounts, simRunning, loading, error, refresh } = useFleet();
  const { message, modal } = AntdApp.useApp();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [formState, setFormState] = useState<FormState | null>(null);
  const [disconnectingIds, setDisconnectingIds] = useState<string[]>([]);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [opError, setOpError] = useState<string | null>(null);
  // Canonical inventory rows (GET /api/devices), used to prefill Edit/Test.
  // `fleet.devices[].username` is the session snapshot and may be empty/stale.
  const inventoryRef = useRef<Record<string, DeviceRecord>>({});
  const disconnectingRef = useRef<Set<string>>(new Set());
  // AntD virtual tables need a numeric scroll.x and explicit column widths; the
  // wrapper width is observed so virtual body rows fill it exactly (same
  // approach as the merged client tables). Non-virtual mode ignores the value.
  const [tableRef, tableWidth] = useTableWidth(VIRTUAL_TABLE_X);

  const devices = fleet.devices;
  const onlineCount = devices.filter((d) => d.online || d.connected).length;
  // >200 devices: virtual body (no expandable rows); DeviceDetail moves to a
  // Drawer opened by the same 详情 button / row click.
  const virtual = devices.length > VIRTUAL_THRESHOLD;
  const virtualTableX = Math.max(VIRTUAL_TABLE_X, tableWidth);
  const virtualHostWidth = Math.floor((virtualTableX - VIRTUAL_FIXED_WIDTH) / 2);
  const virtualNameWidth = virtualTableX - VIRTUAL_FIXED_WIDTH - virtualHostWidth;
  const drawerDevice = selectedId ? devices.find((d) => d.id === selectedId) : undefined;

  // Warm the cache on mount; opening Edit/Test re-fetches the list anyway.
  useEffect(() => {
    let live = true;
    void apiListDevices()
      .then((list) => {
        if (live) inventoryRef.current = indexRecords(list);
      })
      .catch(() => {
        /* on-demand openEdit/openTest retries and reports the error */
      });
    return () => {
      live = false;
    };
  }, []);

  // A removed (or externally pruned) row must not leave a dangling selection.
  useEffect(() => {
    if (selectedId && !devices.some((d) => d.id === selectedId)) setSelectedId(null);
  }, [devices, selectedId]);

  const handleRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      const failure = await refresh();
      // A failed refresh after a successful first load used to be silent;
      // show it in the same dismissible banner as other device-page errors.
      setOpError(failure ? t('shell_load_failed', { error: failure }) : null);
    } finally {
      setRefreshing(false);
    }
  };

  const toggleDetail = (id: string) => {
    setSelectedId((prev) => (prev === id ? null : id));
  };

  const openAdd = () => {
    setOpError(null);
    setFormState({ mode: 'add', record: null });
  };

  // Prefill for Edit/Test always comes from the canonical inventory record
  // (fresh GET /api/devices, falling back to the last cached list). The row's
  // session `username` is not trustworthy: "" before the first connect and
  // the previous login after an edit.
  const loadRecord = async (id: string): Promise<DeviceRecord | null> => {
    try {
      inventoryRef.current = indexRecords(await apiListDevices());
    } catch (e) {
      const cached = inventoryRef.current[id];
      if (cached) return cached;
      const detail = e instanceof ApiError ? e.message : String(e);
      message.error(t('dev_prefill_failed', { error: detail }), 8);
      return null;
    }
    const rec = inventoryRef.current[id];
    if (!rec) {
      message.error(t('dev_prefill_missing'), 8);
      return null;
    }
    return rec;
  };

  const openEdit = async (d: DeviceState) => {
    setOpError(null);
    const record = await loadRecord(d.id);
    if (record) setFormState({ mode: 'edit', record });
  };

  const openTest = async (d: DeviceState) => {
    setOpError(null);
    const record = await loadRecord(d.id);
    if (record) setFormState({ mode: 'test', record });
  };

  const handleSaved = async (record?: DeviceRecord): Promise<void> => {
    if (record) inventoryRef.current[record.id] = record;
    await refresh();
  };

  const handleDisconnect = async (d: DeviceState) => {
    // Per-device guard: other rows stay clickable and each in-flight row is
    // disabled on its own, so a click never silently does nothing.
    if (disconnectingRef.current.has(d.id)) return;
    disconnectingRef.current.add(d.id);
    setDisconnectingIds(Array.from(disconnectingRef.current));
    setOpError(null);
    try {
      await apiDisconnect(d.id);
      message.success(t('dev_disconnect_ok', { target: targetLabel(d) }), 4);
      await refresh();
    } catch (e) {
      const detail = e instanceof ApiError ? e.message : String(e);
      const text = t('dev_disconnect_failed', { error: detail });
      setOpError(text);
      message.error(text, 8);
    } finally {
      disconnectingRef.current.delete(d.id);
      setDisconnectingIds(Array.from(disconnectingRef.current));
    }
  };

  const handleRemove = (d: DeviceState) => {
    const target = targetLabel(d);
    modal.confirm({
      title: t('dev_remove_title', { target }),
      content: (
        <div className="devremove">
          <p className="devremove__warn">{t('dev_remove_confirm')}</p>
          <p className="devremove__extra">{t('dev_remove_confirm_extra')}</p>
        </div>
      ),
      okText: t('dev_remove'),
      okButtonProps: { danger: true },
      cancelText: t('cancel'),
      centered: true,
      onOk: async () => {
        setOpError(null);
        setRemovingId(d.id);
        try {
          // Resolves only after the cleanup + delete job finishes; a failed
          // cleanup rejects here and the backend keeps the inventory record.
          await apiRemoveDevice(d.id);
          delete inventoryRef.current[d.id];
          setSelectedId((prev) => (prev === d.id ? null : prev));
          await refresh();
          message.success(t('dev_remove_ok'), 5);
        } catch (e) {
          const detail = e instanceof ApiError ? e.message : String(e);
          const text = t('dev_remove_failed', { error: detail });
          setOpError(text);
          message.error(text, 12);
          // The record is kept — resync so the row reflects the real state.
          await refresh();
        } finally {
          setRemovingId(null);
        }
      },
    });
  };

  const columns: TableProps<DeviceState>['columns'] = [
    {
      title: t('dev_col_lamp'),
      key: 'lamp',
      width: VIRTUAL_COL_WIDTHS.lamp,
      render: (_value, d) => (
        <span className="devices__lamp-wrap">
          <span
            className={`channel__lamp channel__lamp--${lampFor(d, Boolean(simRunning[d.id]))}`}
            aria-hidden="true"
          />
        </span>
      ),
    },
    {
      title: t('dev_host'),
      dataIndex: 'host',
      key: 'host',
      width: virtual ? virtualHostWidth : undefined,
      render: (_value, d) => <span className="devices__host mono">{d.host}</span>,
    },
    {
      title: t('dev_name'),
      dataIndex: 'name',
      key: 'name',
      width: virtual ? virtualNameWidth : undefined,
      render: (_value, d) =>
        d.name ? (
          <span className="devices__name" title={d.name}>
            {d.name}
          </span>
        ) : (
          <span className="devices__muted">—</span>
        ),
    },
    {
      title: t('dev_col_clients'),
      key: 'clients',
      width: VIRTUAL_COL_WIDTHS.clients,
      align: 'right',
      render: (_value, d) =>
        d.online || d.connected ? (
          <span className="devices__clients mono" data-device-clients={d.id}>
            {clientCounts[d.id] ?? 0}
          </span>
        ) : (
          <span className="devices__muted mono">—</span>
        ),
    },
    {
      title: t('dev_col_online'),
      key: 'online',
      width: VIRTUAL_COL_WIDTHS.online,
      render: (_value, d) => {
        const online = d.online || d.connected;
        return (
          <span className="devices__online">
            <StatusChip tone={online ? 'ok' : 'neutral'}>
              {online ? t('dev_online') : t('dev_offline')}
            </StatusChip>
            {online ? (
              <span className="devices__session">
                {d.connected ? t('connected') : t('disconnected')}
              </span>
            ) : null}
          </span>
        );
      },
    },
    {
      title: t('dev_col_actions'),
      key: 'actions',
      align: 'right',
      width: virtual ? VIRTUAL_COL_WIDTHS.actions : undefined,
      render: (_value, d) => {
        const online = d.online || d.connected;
        const expanded = selectedId === d.id;
        const isSolo =
          scope.restore !== null && scope.ids.length === 1 && scope.ids[0] === d.id;
        const disconnecting = disconnectingIds.includes(d.id);
        const removing = removingId === d.id;
        return (
          <div className="devices__actions" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="devices__act"
              data-action="dev-detail"
              aria-expanded={expanded}
              onClick={() => toggleDetail(d.id)}
            >
              {expanded ? t('dev_detail_hide') : t('dev_detail')}
            </button>
            <button
              type="button"
              className="devices__act"
              data-action="dev-test"
              onClick={() => void openTest(d)}
            >
              {t('dev_test')}
            </button>
            <button
              type="button"
              className="devices__act"
              data-action="dev-edit"
              onClick={() => void openEdit(d)}
            >
              {t('dev_edit')}
            </button>
            <button
              type="button"
              className="devices__act"
              data-action="dev-disconnect"
              disabled={!d.connected || disconnecting}
              onClick={() => void handleDisconnect(d)}
            >
              {disconnecting ? t('busy') : t('disconnect')}
            </button>
            <button
              type="button"
              className="devices__act devices__act--solo"
              data-action="dev-solo"
              aria-pressed={isSolo}
              // Offline soloed devices must remain un-soloable (restore the
              // previous scope), so only block soloing an offline channel.
              disabled={!online && !isSolo}
              title={isSolo ? t('ch_restore') : t('ch_solo_hint')}
              onClick={() => solo(d.id)}
            >
              {t('ch_solo')}
            </button>
            <button
              type="button"
              className="devices__act devices__act--danger"
              data-action="dev-remove"
              disabled={removing}
              onClick={() => handleRemove(d)}
            >
              {removing ? t('dev_removing') : t('dev_remove')}
            </button>
          </div>
        );
      },
    },
  ];

  return (
    <div className="page page--devices" data-page="devices">
      <header className="page-head">
        <h1 className="page-head__title">{t('nav_devices')}</h1>
        <span className="page-head__rule" aria-hidden="true" />
        {devices.length > 0 ? (
          <span className="page-head__count mono">
            {t('dev_count', { total: devices.length, online: onlineCount })}
          </span>
        ) : null}
        <div className="page-head__actions">
          <Button
            icon={<ReloadOutlined />}
            loading={refreshing}
            disabled={loading}
            onClick={() => void handleRefresh()}
            data-action="dev-refresh"
          >
            {t('refresh')}
          </Button>
          <Button type="primary" onClick={openAdd} data-action="dev-add">
            {t('dev_add')}
          </Button>
        </div>
      </header>

      {opError ? (
        <Alert
          type="error"
          showIcon
          closable
          message={opError}
          onClose={() => setOpError(null)}
          data-op-error="1"
        />
      ) : null}

      {loading && devices.length === 0 ? (
        <div className="page-empty page-empty--loading" role="status" aria-live="polite">
          <p className="page-empty__text">{t('shell_loading')}</p>
        </div>
      ) : error && devices.length === 0 ? (
        <div className="page-empty page-empty--error" role="alert">
          <p className="page-empty__text">{t('shell_load_failed', { error })}</p>
          <button type="button" className="btn-amber" onClick={() => void handleRefresh()}>
            {t('refresh')}
          </button>
        </div>
      ) : devices.length === 0 ? (
        <div className="page-empty" data-devices-empty="1">
          <p className="page-empty__text">{t('empty_no_devices')}</p>
          <button
            type="button"
            className="btn-amber"
            onClick={openAdd}
            data-action="dev-add-empty"
          >
            {t('dev_add')}
          </button>
        </div>
      ) : (
        <div className="devices__table-wrap" data-devices-table="1" ref={tableRef}>
          <Table<DeviceState>
            className="devices__table"
            rowKey="id"
            columns={columns}
            dataSource={devices}
            pagination={false}
            size="middle"
            virtual={virtual}
            scroll={virtual ? { x: virtualTableX, y: 560 } : undefined}
            rowClassName={(d) =>
              selectedId === d.id ? 'devices__row devices__row--open' : 'devices__row'
            }
            onRow={(d) => ({ onClick: () => toggleDetail(d.id) })}
            expandable={
              virtual
                ? undefined
                : {
                    // rc-table keeps a previously expanded row mounted (hidden) even
                    // after it is collapsed; render nothing unless it is the open
                    // one so the 5s system-info poll stops when the detail is closed.
                    expandedRowRender: (d) =>
                      selectedId === d.id ? <DeviceDetail deviceId={d.id} /> : null,
                    expandedRowKeys: selectedId ? [selectedId] : [],
                    showExpandColumn: false,
                  }
            }
          />
        </div>
      )}

      {virtual ? (
        <Drawer
          className="devices__drawer"
          open={selectedId !== null}
          onClose={() => setSelectedId(null)}
          title={drawerDevice ? targetLabel(drawerDevice) : t('dev_detail_title')}
          width={760}
          destroyOnClose
        >
          {selectedId ? <DeviceDetail deviceId={selectedId} /> : null}
        </Drawer>
      ) : null}

      {formState ? (
        <DeviceFormModal
          key={`${formState.mode}-${formState.record?.id ?? 'new'}`}
          mode={formState.mode}
          record={formState.record}
          onClose={() => setFormState(null)}
          onSaved={handleSaved}
        />
      ) : null}
    </div>
  );
}
