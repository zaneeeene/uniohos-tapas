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

## Next small source milestone

Develop a host-testable Tapas early-init policy core before constructing a
boot image. This component is **not implemented yet**:

1. Parse cmdline/bootconfig slot declarations and reject conflicting or unknown
   selections without assuming either slot belongs to the port.
2. Consume an identified Tapas module inventory and load metadata to resolve
   the required watchdog, storage and USB dependency order. Missing seeds,
   conflicting providers and dependency cycles must remain explicit failures.
3. Use an injectable module-loading interface so host tests verify that a
   required load failure prevents handoff. Exclude recovery/OTA routing,
   `misc` writes and device deployment commands.
4. Check the generated 5.15 configuration for the early-init features actually
   selected: module loading, devtmpfs, proc/sysfs, and ConfigFS with the chosen
   USB functions. A module setting requires its matching loadable artifact;
   a configuration flag alone is insufficient.

`scripts/audit_stage0_config.py` already records the basic configuration
observations from step 4, distinguishing built-in, module, disabled and unknown
settings. It does not establish module availability, choose USB functions,
implement the policy core or give a boot-readiness verdict.

Acceptance at this step means a compiled policy component plus meaningful host
tests and an offline report tied to exact inputs. It does not mean a bootable
image. Preparing a minimal runtime, image construction, an actual early console
and rollback validation are later steps. Any physical test needs a separate
deliberate device-test request and reviewed restore inputs.
