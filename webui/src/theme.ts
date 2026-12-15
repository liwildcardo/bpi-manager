/**
 * Design tokens for the "bench instrument" theme: the raw color table
 * plus the antd theme factory for both modes. Components never hardcode
 * colors — they read antd tokens or the CSS variables that mirror this
 * table in styles.css (`:root` = dark, `[data-theme='light']` = light).
 *
 * The amber accent is identical in both modes (fill contexts only: buttons,
 * LED, meter segments, active bar); only surfaces and status colors differ.
 */

import { theme, type ThemeConfig } from 'antd';

export type ThemeMode = 'light' | 'dark';

export const COLOR = {
  app: '#131A21',
  panel: '#1A232C',
  raised: '#212C37',
  line: '#2B3844',
  lineStrong: '#3A4855',
  text: '#DBE3EB',
  dim: '#93A1AF',
  amber: '#F5A524',
  ok: '#4FC08D',
  warn: '#E9A13B',
  bad: '#E46A6A',
} as const;

/** Daylight surfaces + ink-grade status colors (AA on light), spec §5. */
export const LIGHT_COLOR = {
  app: '#E7ECF0',
  panel: '#F6F8FA',
  raised: '#FFFFFF',
  line: '#D3DAE1',
  lineStrong: '#B9C3CC',
  text: '#1C2733',
  dim: '#5C6A78',
  amber: '#F5A524',
  ok: '#1E7F58',
  warn: '#A05E00',
  bad: '#C33D3D',
  accentInk: '#8A5A00',
} as const;

const shared = {
  colorPrimary: COLOR.amber,
  colorTextLightSolid: '#141B22', // dark text on amber fills — both modes
  borderRadius: 4,
  fontSize: 13,
  controlHeight: 32,
  fontFamily: "'IBM Plex Sans', 'PingFang SC', 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif",
} as const;

const darkTheme: ThemeConfig = {
  algorithm: theme.darkAlgorithm,
  token: {
    ...shared,
    colorBgBase: COLOR.app,
    colorTextBase: COLOR.text,
    colorError: COLOR.bad,
  },
  components: {
    Table: {
      headerBg: COLOR.raised,
      rowHoverBg: '#1E2833',
      borderColor: COLOR.line,
      headerColor: COLOR.dim,
    },
    Input: { colorBgContainer: '#151D24' },
    Select: { colorBgContainer: '#151D24' },
    Button: { primaryShadow: 'none' },
  },
};

const lightTheme: ThemeConfig = {
  algorithm: theme.defaultAlgorithm,
  token: {
    ...shared,
    colorBgBase: LIGHT_COLOR.panel,
    colorTextBase: LIGHT_COLOR.text,
    colorError: LIGHT_COLOR.bad,
  },
  components: {
    Table: {
      headerBg: '#EDF1F4',
      rowHoverBg: '#EFF3F6',
      borderColor: LIGHT_COLOR.line,
      headerColor: LIGHT_COLOR.dim,
    },
    Input: { colorBgContainer: LIGHT_COLOR.raised },
    Select: { colorBgContainer: LIGHT_COLOR.raised },
    Button: { primaryShadow: 'none' },
  },
};

/** The single entry point App uses: one mode drives antd AND html[data-theme]. */
export function buildTheme(mode: ThemeMode): ThemeConfig {
  return mode === 'light' ? lightTheme : darkTheme;
}
