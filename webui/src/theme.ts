/**
 * K1 "channel console" design tokens (design spec §8): the raw colour table
 * plus the antd theme factory for both modes. Components never hardcode
 * colours — they read antd tokens or the CSS variables that mirror this table
 * in styles.css (`:root` = dark, `[data-theme='light']` = light).
 *
 * Dark palette: ink #0A1214, panels #0F1B1F / #14262C, hairline #1F353D,
 * text #CFE0E4, dim #7E969C, amber accent #FFB020, link-ok green #3FDC97,
 * fault red #FF6262, data cyan #56C8E8. Light mode is derived from the same
 * ten tokens: bright surfaces and ink-grade status accents so text keeps AA
 * contrast on white; the amber accent becomes a darker ink-grade amber there.
 *
 * `html[data-theme]` (set before first paint by index.html) and the antd
 * theme are both driven by the same `ThemeMode`.
 */

import { theme, type ThemeConfig } from 'antd';

export type ThemeMode = 'light' | 'dark';

export const COLOR = {
  ink: '#0A1214',
  panel: '#0F1B1F',
  panel2: '#14262C',
  line: '#1F353D',
  lineStrong: '#2B4650',
  text: '#CFE0E4',
  dim: '#7E969C',
  amber: '#FFB020',
  green: '#3FDC97',
  red: '#FF6262',
  cyan: '#56C8E8',
  console: '#081012',
  input: '#0C181B',
} as const;

/** Daylight derivative of the same ten tokens (ink-grade status colours for AA). */
export const LIGHT_COLOR = {
  ink: '#EEF2F3',
  panel: '#FFFFFF',
  panel2: '#EAF0F1',
  line: '#D2DDE0',
  lineStrong: '#B5C6C9',
  text: '#14262A',
  dim: '#5E7479',
  amber: '#A45F00',
  green: '#167D52',
  red: '#C43D3D',
  cyan: '#167A96',
  console: '#F5F8F8',
  input: '#FFFFFF',
} as const;

const FONT_SANS = "'IBM Plex Sans', 'PingFang SC', 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif";

function makeTheme(mode: ThemeMode): ThemeConfig {
  const c = mode === 'light' ? LIGHT_COLOR : COLOR;
  return {
    algorithm: mode === 'light' ? theme.defaultAlgorithm : theme.darkAlgorithm,
    token: {
      // Amber is the primary accent in both modes (selected / active / fill).
      colorPrimary: c.amber,
      // Dark ink on bright amber in dark mode; white on the ink-grade amber in
      // light mode so primary buttons stay readable.
      colorTextLightSolid: mode === 'light' ? '#FFFFFF' : '#141B22',
      colorError: c.red,
      colorSuccess: c.green,
      colorWarning: c.amber,
      colorInfo: c.cyan,
      colorBgBase: c.ink,
      colorBgLayout: c.ink,
      colorBgContainer: c.panel,
      colorBgElevated: c.panel2,
      colorTextBase: c.text,
      colorBorder: c.line,
      colorBorderSecondary: c.line,
      borderRadius: 6,
      fontSize: 13,
      controlHeight: 32,
      fontFamily: FONT_SANS,
    },
    components: {
      Table: {
        headerBg: c.panel2,
        rowHoverBg: mode === 'light' ? '#F3F7F7' : '#152A31',
        borderColor: c.line,
        headerColor: c.dim,
      },
      Input: { colorBgContainer: c.input },
      Select: { colorBgContainer: c.input },
      Button: { primaryShadow: 'none' },
      Modal: { contentBg: c.panel, headerBg: c.panel },
      Tooltip: { colorBgSpotlight: c.panel2, colorTextLightSolid: c.text },
    },
  };
}

const darkTheme = makeTheme('dark');
const lightTheme = makeTheme('light');

/** The single entry point App uses: one mode drives antd AND html[data-theme]. */
export function buildTheme(mode: ThemeMode): ThemeConfig {
  return mode === 'light' ? lightTheme : darkTheme;
}
