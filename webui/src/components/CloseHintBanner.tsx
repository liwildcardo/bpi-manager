/**
 * One-time hint explaining the tab-close semantics. The native confirm
 * dialog's wording is browser-controlled and cannot say this itself.
 */

import { useState } from 'react';
import { Alert, Button } from 'antd';
import { useI18n } from '../i18n';

const DISMISS_KEY = 'bpi-close-hint-dismissed';

function isDismissed(): boolean {
  try {
    return localStorage.getItem(DISMISS_KEY) === '1';
  } catch {
    return false;
  }
}

export default function CloseHintBanner() {
  const { t } = useI18n();
  const [dismissed, setDismissed] = useState(isDismissed);

  if (dismissed) return null;

  return (
    <Alert
      type="info"
      showIcon
      message={t('close_hint')}
      action={
        <Button
          size="small"
          onClick={() => {
            try {
              localStorage.setItem(DISMISS_KEY, '1');
            } catch {
              /* ignore */
            }
            setDismissed(true);
          }}
        >
          {t('close_hint_ok')}
        </Button>
      }
    />
  );
}
