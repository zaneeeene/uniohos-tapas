#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check a compiled kernel's symbol table against the selected pinned references.
# No module loading, image construction, or vendor-byte publication.
set -Eeuo pipefail

task_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$task_root"
if (( $# != 2 )); then
    printf 'Usage: %s BUILT_MODULE_SYMVERS DIAGNOSTIC_DIRECTORY\n' "$0" >&2
    exit 2
fi
task_symvers=$1
task_dist=$2
task_stage=preflight
python3 - "$task_dist" <<'PY'
import pathlib, sys
root = pathlib.Path.cwd()
dest = pathlib.Path(sys.argv[1]).resolve()
if not any(dest.is_relative_to(root / p) for p in ('out', 'dist')):
    print('Reference ABI diagnostics must be inside out/ or dist/', file=sys.stderr)
    raise SystemExit(2)
PY
mkdir -p "$task_dist" "$task_root/out/reference-abi"

finish() {
    local task_exit=$?
    trap - EXIT
    python3 - "$task_dist" "$task_stage" "$task_exit" <<'PY'
import json, pathlib, sys
root = pathlib.Path.cwd()
dest = pathlib.Path(sys.argv[1]).resolve()
if not any(dest.is_relative_to(root / p) for p in ('out', 'dist')):
    raise SystemExit('Reference ABI diagnostics must be inside out/ or dist/')
(dest / 'reference-abi-result.json').write_text(json.dumps({
    'kind': 'selected-public-reference-symbol-crc-check',
    'last_stage': sys.argv[2],
    'exit_code': int(sys.argv[3]),
    'physical_boot_tested': False,
    'current_phone_vendor_match_verified': False,
}, indent=2) + '\n')
PY
    exit "$task_exit"
}
trap finish EXIT

python3 scripts/fetch_sources.py --verify-only modules
task_stage=reference-module-selection
python3 scripts/select_reference_modules.py \
    --root "$task_root/upstream/modules/modules" \
    --paths "$task_root/out/reference-abi/reference-modules.txt" \
    --report "$task_dist/reference-module-selection.json"
task_stage=vendor-abi
python3 - "$task_symvers" "$task_dist/reference-module-selection.json" "$task_dist/vendor-abi.json" <<'PY'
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
