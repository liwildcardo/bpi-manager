// Verified simulation download sources: every entry survived a FULL
// rate-limited (128K) download on the real BPi path (2026-12-16/17 audit,
// see probe-results-3.json slow_test records). 50-500MB files only; no
// churny "latest" URLs. Regenerate probe-results-3.json alongside any edit.
export interface DownloadPreset {
  /** Site label (中文) */
  site: string;
  /** File name for display */
  name: string;
  /** Direct URL; the simulation follows redirects (-L) */
  url: string;
  /** Verified size in bytes */
  bytes: number;
}

export const downloadPresets: DownloadPreset[] = [
  {"site": "kernel.org", "name": "linux-4.19.324.tar.xz", "url": "https://cdn.kernel.org/pub/linux/kernel/v4.x/linux-4.19.324.tar.xz", "bytes": 106789616},
  {"site": "kernel.org", "name": "linux-5.15.166.tar.xz", "url": "https://cdn.kernel.org/pub/linux/kernel/v5.x/linux-5.15.166.tar.xz", "bytes": 126683128},
  {"site": "kernel.org", "name": "linux-6.6.69.tar.xz", "url": "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.6.69.tar.xz", "bytes": 140462484},
  {"site": "kernel.org", "name": "linux-6.12.9.tar.xz", "url": "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.9.tar.xz", "bytes": 147988468},
  {"site": "Alpine官网", "name": "alpine-standard-3.20.10-x86_64.iso", "url": "https://dl-cdn.alpinelinux.org/alpine/v3.20/releases/x86_64/alpine-standard-3.20.10-x86_64.iso", "bytes": 203423744},
  {"site": "Mozilla归档", "name": "firefox-133.0.tar.bz2", "url": "https://archive.mozilla.org/pub/firefox/releases/133.0/linux-x86_64/en-US/firefox-133.0.tar.bz2", "bytes": 89436257},
  {"site": "Mozilla归档", "name": "firefox-128.0esr.tar.bz2", "url": "https://archive.mozilla.org/pub/firefox/releases/128.0esr/linux-x86_64/en-US/firefox-128.0esr.tar.bz2", "bytes": 86549393},
  {"site": "Mozilla归档", "name": "Thunderbird Setup 128.5.0esr.exe", "url": "https://archive.mozilla.org/pub/thunderbird/releases/128.5.0esr/win64/en-US/Thunderbird%20Setup%20128.5.0esr.exe", "bytes": 66536512},
  {"site": "阿里云镜像", "name": "modloop-lts", "url": "https://mirrors.aliyun.com/alpine/v3.20/releases/x86_64/netboot-3.20.10/modloop-lts", "bytes": 146665472},
  {"site": "Go官网", "name": "go1.22.9.linux-amd64.tar.gz", "url": "https://go.dev/dl/go1.22.9.linux-amd64.tar.gz", "bytes": 68990595},
  {"site": "Go官网", "name": "go1.23.4.linux-amd64.tar.gz", "url": "https://go.dev/dl/go1.23.4.linux-amd64.tar.gz", "bytes": 73645095},
  {"site": "Go官网", "name": "go1.23.4.windows-amd64.zip", "url": "https://go.dev/dl/go1.23.4.windows-amd64.zip", "bytes": 81942945},
  {"site": "Azul Zulu", "name": "zulu21.38.21-ca-jdk21.0.5-win_x64.msi", "url": "https://cdn.azul.com/zulu/bin/zulu21.38.21-ca-jdk21.0.5-win_x64.msi", "bytes": 185769984},
  {"site": "BellSoft JDK", "name": "bellsoft-jdk21.0.5+11-windows-amd64.msi", "url": "https://download.bell-sw.com/java/21.0.5+11/bellsoft-jdk21.0.5+11-windows-amd64.msi", "bytes": 215699456},
  {"site": "Kubernetes", "name": "kubectl", "url": "https://dl.k8s.io/release/v1.31.4/bin/linux/amd64/kubectl", "bytes": 56381592},
  {"site": "MongoDB", "name": "mongodb-linux-x86_64-ubuntu2204-7.0.14.tgz", "url": "https://fastdl.mongodb.org/linux/mongodb-linux-x86_64-ubuntu2204-7.0.14.tgz", "bytes": 84712210},
  {"site": "npmmirror二进制", "name": "electron-v33.2.1-win32-x64.zip", "url": "https://registry.npmmirror.com/-/binary/electron/33.2.1/electron-v33.2.1-win32-x64.zip", "bytes": 115019899},
];
