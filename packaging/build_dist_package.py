r"""Build the distribute-able zip: exe + 使用说明 + firmware/ (方案 A).

Flow (design: docs/superpowers/specs/2026-11-13-distribution-package-design.md;
executed-time rulings are in that doc's 修订记录 section):

1. verify webapp/static matches webui/dist (stale frontend check)
2. run ``build_exe.py --skip-integrate`` — WITHOUT ``--out``: its own label
   gate rejects a workspace-staged copy, and staging lives inside the
   workspace (python-child writes outside the workspace hang under this
   session's sandbox)
3. check the exe's mandatory label with ``icacls`` — a WARNING, not a hard
   gate: a zip does not store NTFS security descriptors, so recipients
   extract a clean, normally-labeled copy; the label only affects running
   the exe directly from this tree
4. assemble ``bpi-vif-manager/`` (exe + generated 使用说明.txt + firmware/)
5. zip to ``dist/bpi-vif-manager-v<date>.zip`` (move it out afterwards with
   a shell command if desired; normal machines may pass ``--out`` anywhere)

Run: ``.build-venv\\Scripts\\python.exe packaging\\build_dist_package.py``
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
LOW_LABEL = "Mandatory Label\\Low Mandatory Level"

README_TEMPLATE = """VIFLEET（Web 版）使用说明
版本: {version}
========================================

一、运行（无需安装任何环境）
--------------------------------
1. 解压本压缩包到任意普通文件夹（如桌面）。
2. 双击 bpi-vif-manager-web.exe。
3. 浏览器会自动打开工具界面（若未自动打开，手动访问
   http://127.0.0.1:8765 ，端口被占用时自动顺延，以启动后日志为准）。
4. 在顶部连接栏输入 BPi 地址（如 192.168.199.1）、用户名 root、密码，
   点击「连接」。地址会自动记住，下次打开无需重填。

二、首次运行被 SmartScreen 拦截？
--------------------------------
本程序未经代码签名，首次从网上下载后 Windows 可能弹出
「Windows 已保护你的电脑」——点击「更多信息」→「仍要运行」即可。
（解压自可信渠道的本地拷贝通常不会出现。）

三、BPi 首次配置（新设备一次性执行）
--------------------------------
将 firmware/ 下的文件传到 BPi 并执行：
  scp firmware/*.apk firmware/setup.sh root@<BPi地址>:/tmp/
  ssh root@<BPi地址> "sh /tmp/setup.sh"
该脚本会配置 ubus 端点、放行 HTTP、并离线安装 tcpdump 与
curl（业务仿真下载所需），无需联网。

四、功能前提与注意事项
--------------------------------
- 业务仿真、抓包、温度/风扇、软件包安装、退出清理等 SSH 类功能，
  需要 BPi 开启 SSH（dropbear，22 端口）；纯 ubus 功能（连接、
  扫描、虚拟无线/有线客户端、系统信息）不受影响。
- 业务仿真需设备已装 curl（见第三节 setup.sh，或用「软件包安装」
  页面上传 firmware/ 中的 .apk 安装）。
- 「软件包安装」上传 .apk 时依赖须一并选中、顺序无所谓：离线安装
  不访问软件源，漏依赖会报「缺少依赖包: xxx」；最省事是把
  firmware/ 下的 .apk 全选上传。
- 下载数据在 BPi 上直接丢弃，不占用设备存储。

五、退出（重要）
--------------------------------
请使用页面右上角的「退出」按钮：会先自动清理 BPi 上本工具创建的
虚拟无线/有线客户端与 WAN 抑制标记，再关闭程序。
直接关闭浏览器或结束进程不会清理设备残留（下次连接时工具会自动
发现并可一键清理）。

六、常见问题
--------------------------------
- 双击没反应/没开浏览器：稍等几秒重试，或手动访问
  http://127.0.0.1:8765 ；仍不行请查看运行日志
  工具目录\\logs\\app.log（与 exe 同级）
- 提示「无法通过 SSH 连接设备」：在 BPi 上开启 SSH 服务
  （LuCI「系统→启动项」启用 dropbear，或串口执行
  /etc/init.d/dropbear enable && /etc/init.d/dropbear start）。
- 运行环境：Windows 10/11 64 位 + 自带浏览器，无需 Python/Node。
"""


def has_low_label(icacls_text: str) -> bool:
    return LOW_LABEL in icacls_text


def check_exe_label(exe: Path) -> str | None:
    """None when clean; a reason string when low-labeled or icacls fails."""
    if not exe.is_file():
        return f"icacls: exe not found: {exe}"
    try:
        proc = subprocess.run(
            ["icacls", str(exe)], capture_output=True, text=True, timeout=30
        )
    except OSError as e:
        return f"icacls failed to run: {e}"
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return f"icacls failed: {detail or proc.returncode}"
    if has_low_label(proc.stdout):
        return (
            f"low mandatory label present on {exe.name} "
            "(build with --out outside the project tree)"
        )
    return None


def check_static_sync(static_dir: Path, dist_dir: Path) -> str | None:
    """None when the served frontend matches webui/dist; else a reason."""
    static_index = static_dir / "index.html"
    dist_index = dist_dir / "index.html"
    if not static_index.is_file():
        return f"missing {static_index}"
    if not dist_index.is_file():
        return f"missing {dist_index} (build the frontend first: cd webui && pnpm build)"
    if static_index.read_bytes() != dist_index.read_bytes():
        return "webapp/static differs from webui/dist (rebuild frontend, then re-copy)"
    return None


def write_readme(dest: Path, version: str) -> None:
    dest.write_text(README_TEMPLATE.replace("{version}", version), encoding="utf-8")


def stage_package(
    exe: Path,
    readme_src: Path | None,
    firmware_dir: Path,
    stage_root: Path,
    version: str | None = None,
) -> Path:
    """Assemble stage_root/bpi-vif-manager/{exe, 使用说明.txt, firmware/}."""
    root = stage_root / "bpi-vif-manager"
    if stage_root.exists():
        shutil.rmtree(stage_root)
    root.mkdir(parents=True)
    shutil.copy2(exe, root / exe.name)
    if readme_src is not None:
        shutil.copy2(readme_src, root / "使用说明.txt")
    else:
        write_readme(root / "使用说明.txt", version or date.today().isoformat())
    shutil.copytree(firmware_dir, root / "firmware")
    return root


def make_zip(stage_root: Path, zip_path: Path) -> int:
    """Zip stage_root's contents (root folder = bpi-vif-manager/). Returns count."""
    if zip_path.exists():
        zip_path.unlink()
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(stage_root.rglob("*")):
            arcname = path.relative_to(stage_root).as_posix()
            if path.is_file():
                zf.write(path, arcname)
                count += 1
            else:
                zf.writestr(arcname + "/", "")
    return count


def resolve_version(cli_version: str | None) -> str:
    """Version label for the zip name and 使用说明: CLI wins, else today."""
    return cli_version if cli_version else date.today().isoformat()


def zip_name(version: str) -> str:
    return f"bpi-vif-manager-v{version}.zip"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the distribution zip")
    parser.add_argument(
        "--out",
        default=None,
        help="output zip path (default: <project-parent>/bpi-vif-manager-v<date>.zip)",
    )
    parser.add_argument(
        "--version",
        default=None,
        help="version label for the zip name and 使用说明 (default: today's date)",
    )
    args = parser.parse_args(argv)

    version = resolve_version(args.version)
    # Default inside the project's dist/: python-child writes outside the
    # workspace hang under this sandbox (normal machines may point anywhere).
    # Move the finished zip out with a shell command afterwards if desired.
    zip_path = Path(args.out) if args.out else (
        PROJECT / "dist" / zip_name(version)
    )

    # 1. frontend freshness
    reason = check_static_sync(
        PROJECT / "src" / "bpi_vif_manager" / "webapp" / "static",
        PROJECT / "webui" / "dist",
    )
    if reason:
        print(f"[FAIL] frontend not in sync: {reason}")
        return 1
    print("[1/5] frontend static in sync")

    # 2. build the exe into the workspace (python-child writes outside the
    #    workspace hang under this session's sandbox; on a normal machine
    #    tempfile points to the real %TEMP%). NOTE: a copy inside the
    #    workspace inherits the tree's Low mandatory label — see the label
    #    step below for why that does NOT affect recipients.
    #    build_exe runs WITHOUT --out: its own label gate would reject a
    #    workspace-staged copy; its output here is informational.
    staging = Path(tempfile.mkdtemp(prefix="bpi-dist-"))
    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(PROJECT / "packaging" / "build_exe.py"),
                "--skip-integrate",
            ],
            cwd=PROJECT,
        )
        if proc.returncode != 0:
            print("[FAIL] build_exe.py failed")
            return 1
        exe = PROJECT / "dist" / "bpi-vif-manager-web.exe"
        if not exe.is_file():
            print(f"[FAIL] expected exe missing: {exe}")
            return 1
        print(f"[2/5] exe built -> {exe}")

        # 3. label status — WARNING, not a hard gate (see ruling): a zip does
        #    not store NTFS security descriptors, so recipients extract a
        #    clean, normally-labeled copy; the label only affects running the
        #    exe directly from this tree (local smoke extracts elsewhere).
        label_reason = check_exe_label(exe)
        if label_reason:
            print(f"[WARN] {label_reason}")
            print("       (informational: labels do not travel inside the zip)")
        else:
            print("[3/5] label check passed (no Low Mandatory Level)")

        # 4. assemble bpi-vif-manager/
        stage_root = staging / "stage"
        root = stage_package(exe, None, PROJECT / "firmware", stage_root, version)
        print(f"[4/5] staged: {root}")

        # 5. zip
        count = make_zip(stage_root, zip_path)
        size_mb = zip_path.stat().st_size / 1024 / 1024
        print(f"[5/5] zip written: {zip_path} ({size_mb:.1f} MB, {count} entries)")
        print("DONE")
        return 0
    finally:
        shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
