#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build source artifacts only. No boot-image constructor or flashing commands.
set -Eeuo pipefail

task_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$task_root"
task_kernel="$task_root/upstream/kernel"
task_clang="$task_root/upstream/toolchain/clang-r450784e"
task_modules="$task_root/upstream/modules/modules"
task_out="$task_root/out/kernel"
task_dist="$task_root/dist/kernel-baseline"
task_stage=preflight
task_mode=${1:-build}
task_jobs=${JOBS:-2}

if [[ "$task_mode" != build && "$task_mode" != configure ]]; then
    printf 'Usage: %s [build|configure]\n' "$0" >&2
    exit 2
fi
if [[ ! "$task_jobs" =~ ^[1-4]$ ]]; then
    printf 'JOBS must be between 1 and 4 for this baseline workflow.\n' >&2
    exit 2
fi
mkdir -p "$task_out" "$task_dist"

finish() {
    local task_exit=$?
    trap - EXIT
    export TASK_BUILD_EXIT="$task_exit" TASK_BUILD_STAGE="$task_stage" TASK_BUILD_MODE="$task_mode"
    python3 - "$task_dist" <<'PY'
import json, os, pathlib
dest = pathlib.Path(__import__('sys').argv[1])
result = {
    "kind": "android13-5.15-kernel-baseline",
    "mode": os.environ["TASK_BUILD_MODE"],
    "last_stage": os.environ["TASK_BUILD_STAGE"],
    "exit_code": int(os.environ["TASK_BUILD_EXIT"]),
    "uniohos_kernel_integration": False,
    "boot_image_assembled": False,
    "physical_boot_tested": False,
    "current_phone_vendor_match_verified": False,
}
(dest / "build-result.json").write_text(json.dumps(result, indent=2) + "\n")
PY
    exit "$task_exit"
}
trap finish EXIT
exec > >(tee "$task_dist/build.log") 2>&1

if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
    printf 'This recipe needs an x86_64 GNU/Linux host for the locked AOSP compiler.\n' >&2
    exit 2
fi
for task_cmd in python3 make gcc flex bison bc perl pahole cpio xz lz4 depmod; do
    command -v "$task_cmd" >/dev/null || { printf 'Missing host tool: %s\n' "$task_cmd" >&2; exit 2; }
done
for task_path in "$task_kernel/Makefile" "$task_clang/bin/clang" "$task_modules"; do
    [[ -e "$task_path" ]] || { printf 'Missing input: %s; run the pinned source fetcher first.\n' "$task_path" >&2; exit 2; }
done
python3 - "$task_root" <<'PY'
import json, pathlib, subprocess, sys
root = pathlib.Path(sys.argv[1])
lock = json.loads((root / 'sources.lock.json').read_text())
for name in ('kernel', 'toolchain', 'modules'):
    repo = root / 'upstream' / name
    expected = lock['sources'][name]['commit']
    actual = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != expected:
        raise SystemExit(f'{name}: expected {expected}, found {actual}')
    subprocess.run(['git', '-C', str(repo), 'diff', '--exit-code', 'HEAD', '--'], check=True)
    if subprocess.check_output(['git', '-C', str(repo), 'ls-files', '--others', '--exclude-standard'], text=True).strip():
        raise SystemExit(f'{name}: untracked source files require review')
PY

task_free_kib=$(df -Pk "$task_out" | awk 'NR == 2 { print $4 }')
if (( task_free_kib < 20 * 1024 * 1024 )); then
    printf 'Need at least 20 GiB free after fetching inputs; found %s KiB.\n' "$task_free_kib" >&2
    exit 2
fi
export PATH="$task_clang/bin:$PATH"
export ARCH=arm64 LLVM=1 LLVM_IAS=1
export CROSS_COMPILE=aarch64-linux-gnu- CROSS_COMPILE_COMPAT=arm-linux-gnueabihf-
export KBUILD_BUILD_USER=uniohos-tapas KBUILD_BUILD_HOST=github-actions KBUILD_BUILD_VERSION=1
export SOURCE_DATE_EPOCH
SOURCE_DATE_EPOCH=$(git -C "$task_kernel" show -s --format=%ct HEAD)
export KBUILD_BUILD_TIMESTAMP
KBUILD_BUILD_TIMESTAMP=$(date -u -d "@$SOURCE_DATE_EPOCH" '+%a %b %d %T UTC %Y')
export KCFLAGS=-D__ANDROID_COMMON_KERNEL__
clang --version | tee "$task_dist/compiler.txt"
cp sources.lock.json "$task_dist/"
cp kernel/tapas-baseline.config "$task_dist/config.fragment"
cp "$task_kernel/COPYING" "$task_dist/kernel-COPYING"
printf '%s\n' 'Baseline compile only: no UniOHOS boot integration, no boot.img and no physical runtime verification.' > "$task_dist/STATUS.txt"

task_stage=configure
make -C "$task_kernel" O="$task_out" gki_defconfig
"$task_kernel/scripts/kconfig/merge_config.sh" -m -O "$task_out" "$task_out/.config" "$task_root/kernel/tapas-baseline.config"
make -C "$task_kernel" O="$task_out" olddefconfig
cp "$task_out/.config" "$task_dist/kernel.config"
python3 scripts/audit_stage0_config.py --config "$task_out/.config" \
    --report "$task_dist/stage0-config-observations.json"
for task_required in CONFIG_LTO_CLANG_THIN=y CONFIG_CFI_CLANG=y CONFIG_MODVERSIONS=y CONFIG_MODULES=y; do
    if ! grep -qxF "$task_required" "$task_out/.config"; then
        printf 'Required configuration did not survive olddefconfig: %s\n' "$task_required" >&2
        exit 2
    fi
done
make -s -C "$task_kernel" O="$task_out" kernelrelease > "$task_dist/kernel.release"
if [[ "$task_mode" == configure ]]; then
    task_stage=configured
    exit 0
fi

task_stage=compile
make -C "$task_kernel" O="$task_out" -j"$task_jobs" Image modules
cp "$task_out/arch/arm64/boot/Image" "$task_dist/"
cp "$task_out/Module.symvers" "$task_out/System.map" "$task_dist/"
task_stage=install-built-modules
make -C "$task_kernel" O="$task_out" INSTALL_MOD_PATH="$task_out/installed" INSTALL_MOD_STRIP=1 modules_install
# These are modules compiled from the locked GPL kernel, never the vendor inputs.
tar -C "$task_out/installed" --exclude=build --exclude=source -cJf "$task_dist/built-modules.tar.xz" lib
(
    cd "$task_dist"
    sha256sum Image Module.symvers System.map kernel.config built-modules.tar.xz > SHA256SUMS
)

task_stage=reference-module-selection
python3 scripts/select_reference_modules.py \
    --root "$task_modules" \
    --paths "$task_out/reference-modules.txt" \
    --report "$task_dist/reference-module-selection.json"
task_stage=vendor-abi
python3 - "$task_out/Module.symvers" "$task_dist/reference-module-selection.json" "$task_dist/vendor-abi.json" <<'PY'
import json, pathlib, sys
sys.path.insert(0, 'scripts')
from check_vendor_abi import main
selection = json.loads(pathlib.Path(sys.argv[2]).read_text())
if selection.get('status') != 'selected' or not selection.get('selected'):
    raise SystemExit('No complete reference module selection')
args = ['--symvers', sys.argv[1], '--report', sys.argv[3]]
for entry in selection['selected']:
    args.extend(['--modules', entry['path']])
raise SystemExit(main(args))
PY
task_stage=complete
