# Tapas Stage-0 source plan

Stage 0 is the next early-boot milestone, **not a completed result**. This
project has no bootable UniOHOS system, complete OpenHarmony rootfs or verified
Tapas early-init image. The work below is source development and offline
verification; it performs no device writes or physical boot tests.

## What the pinned upstream provides

The references below use the exact UniOHOS core commit in
[`sources.lock.json`](../sources.lock.json). Its C implementations are useful
starting material, but contain these device-specific assumptions:

| Source | Assumption to replace or exclude |
| --- | --- |
| [PID1 entry](https://github.com/UniOHOS/core/blob/0e96be22c1bab5f015330e7d2b2b150db4a85f01/early-bringup/stage1-init/src/dijun_stage1_main.c#L109) | Treats `_a` as stock and `_b` as the port; names `O1_dijun`, `recovery_b` and a separate `hmos-probe`. Tapas has no selected test slot or implemented equivalent. |
| [Early module loader](https://github.com/UniOHOS/core/blob/0e96be22c1bab5f015330e7d2b2b150db4a85f01/early-bringup/stage1-init/src/stage1_router.c#L175) | Hardcodes XRING watchdog, storage, USB and display modules. Its aggregate return value does not report individual required-module failures. |
| [Boot-command consumption](https://github.com/UniOHOS/core/blob/0e96be22c1bab5f015330e7d2b2b150db4a85f01/early-bringup/stage1-init/common/dijun_boot_ctrl.c#L234) | Opens `misc` read/write and clears a command block at `misc+0x1000`. That offset is not established as available on Tapas, and this initial adapter must exclude that write path. |
| [USB UDC guard](https://github.com/UniOHOS/core/blob/0e96be22c1bab5f015330e7d2b2b150db4a85f01/early-bringup/usb-udc-guard/src/dijun_usb_udc_guard.c#L42) | Defaults to `e1ac0000.dwc3` and Dijun paths. It supports configurable roots/controller/gadget and dry-run operation, but expects a ConfigFS gadget to exist; it does not supply the complete Qualcomm early USB setup. |

The pinned core, builder and GKI SDK do **not** supply a Linux 5.15
OpenHarmony kernel patch stack. The selected kernel is an Android baseline.
Before adding HDF, access-token/Binder or other OpenHarmony interfaces, select
an exact userspace release and review its matching kernel contracts. Repeat
vendor-module compatibility checks after changes affecting exported symbols,
types or configuration.

The GKI SDK can inspect classic `__versions` module tables, but its
[`kcfi-ko-gate` default module size](https://github.com/UniOHOS/gki-sdk/blob/4555a304ea7572f98d59a7dd97efaa635a3377bb/gki_porting_sdk/tools/kcfi-ko-gate.py#L29)
is `0x680`, derived from the newer kernel reference. It is not an established
5.15 Tapas requirement. The local ABI report also remains a symbol-CRC check;
it does not establish successful module loading or hardware operation.

## Implemented host policy

The first policy core is implemented in portable C with no device operations:

- [`slot_policy`](../stage0/slot_policy.h) resolves explicit cmdline and flat
  bootconfig declarations. It rejects missing, malformed, conflicting and
  duplicate values and never assigns stock/test ownership to a slot. Input
  buffers are bounded; nested bootconfig syntax is unsupported and rejected.
- [`module_policy`](../stage0/module_policy.h) validates a caller-supplied graph
  and explicit required seeds, then orders their hard dependencies. Missing
  seeds, invalid indices, cycles and colliding kernel identities fail. An
  injectable loader stops at the first required failure; no kernel loader or
  handoff is supplied. Host tests exercise failure propagation with callbacks.

The module interface takes plain identities without paths or `.ko` suffixes.
It detects `-`/`_` name collisions. It validates every supplied graph row, even
if a row is unreachable from the seeds, before returning a selected order.
It does not infer firmware, soft dependencies, built-in providers or a complete
hardware inventory. The public reference's complete 86-module early load list
is the initial metadata candidate; reducing it or selecting Qualcomm USB
requirements requires further evidence.

Run the native tests on Termux or Linux with a C99 compiler:

```sh
python3 -B scripts/test_stage0.py
```

The runner compiles both components with strict warnings, runs their C tests,
and writes source hashes and compiler identity to ignored
`out/stage0-host-tests.json`. CI also runs the Python integration tests against
the compiled C policy. Passing these tests establishes host policy behavior.

## Offline probe

[`scripts/probe_stage0.py`](../scripts/probe_stage0.py) compiles private source
snapshots and checks explicitly supplied files. Its JSON report contains hashes
of cmdline, bootconfig, module manifest and configuration inputs, plus the
compiled source hashes. It records recognized slot declarations without copying
raw command-line or bootconfig contents into the report.

The manifest format is a declared graph, for example this **synthetic fixture**:

```json
{
  "schema_version": 1,
  "description": "Synthetic example, not Tapas hardware metadata",
  "modules": [
    {"name": "fake_bus", "dependencies": []},
    {"name": "fake_storage", "dependencies": ["fake_bus"]}
  ],
  "required": ["fake_storage"]
}
```

Prepare reviewed input files in ignored `local/`, then run:

```sh
python3 -B scripts/probe_stage0.py \
  --cmdline local/cmdline.txt --bootconfig local/bootconfig.txt \
  --manifest local/module-policy.json \
  --kernel-config local/build-47773862336/kernel.config \
  --report out/stage0-probe.json
```

Exit 0 means the supplied policy inputs were accepted; exit 2 means blocked or
invalid inputs. Neither result loads modules or permits a runtime handoff.
Do not substitute an invented slot when a declaration cannot be read.

The probe currently requires built-in `CONFIG_MODULES`, `CONFIG_DEVTMPFS`,
`CONFIG_PROC_FS` and `CONFIG_SYSFS`. Static device-node provisioning is not
implemented, so disabled devtmpfs blocks these inputs. The existing baseline
has devtmpfs disabled and is expected to be blocked. The configuration auditor
also records ConfigFS and USB candidate options without selecting or implementing
a gadget, controller or logging channel.

The first local reference probe verified four public load/dependency metadata
files against the corrected CI selection's hashes. Its 323-row declared graph
produced an 86-module early order with no graph errors. The overall probe stayed
blocked: this Termux session could not read `/proc/cmdline` or `/proc/bootconfig`,
and the compiled baseline has devtmpfs disabled. Empty slot inputs recorded
that missing evidence; no slot was inferred. This metadata exercise does not
establish that those reference modules match the current phone.

## Remaining runtime work

The policy is not a PID1 implementation. A consistent current-phone early-module,
kernel, vendor and DT input set is still required, along with resolution of ABI
unknowns. A real loader must verify module artifacts and propagate failures,
establish device nodes, mount order and watchdog handling, and provide a working
Qualcomm debug channel before any handoff is implemented. Recovery/OTA routing,
`misc` writes and device deployment commands are absent from this component.

Preparing the minimal runtime, OpenHarmony interface integration, image
construction, an actual early console and rollback validation remain later
steps. Any physical test needs a separate deliberate device-test request and
reviewed restore inputs. No bootable image or physical Stage-0 result is claimed.
