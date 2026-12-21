"""Automated verification suite for wto_native.dll, wto_inject.exe, Mode A inheritance, and P0/P1 policies."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "WOP" / "tools" / "das_bridge"))

from resolver.zydis_bridge import OP_IMM, OP_MEM, ZydisBridge, fingerprint_window
from verify_das_bridge import check_bridge_files, parse_strict_blk, validate_blk_against_symbols


def sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run_host(host: Path, dll: Path, manifest: dict, tier_mode: str = "all", env_extra: dict[str, str] | None = None) -> tuple[dict, dict]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sym_path = tmp_dir / "symbols.json"
        rep_path = tmp_dir / "report.json"
        sym_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        env = os.environ.copy()
        env.pop("WOP_ENABLE_USER_SKINS", None)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(
            [str(host), str(dll), str(sym_path), str(rep_path), tier_mode],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        host_out = json.loads(proc.stdout.strip())
        rep_out = json.loads(rep_path.read_text(encoding="utf-8"))
        return host_out, rep_out


def main() -> int:
    bin_dir = ROOT / "native" / "bin"
    host = bin_dir / "test_host.exe"
    dll = bin_dir / "wto_native.dll"
    injector = bin_dir / "wto_inject.exe"
    zydis = ZydisBridge()

    inspect = json.loads(
        subprocess.run([str(host), "--inspect"], capture_output=True, text=True, check=True).stdout.strip()
    )
    host_sha = sha256_file(host)

    add_rva = int(inspect["addRva"], 16)
    add_bytes = bytes.fromhex(inspect["addBytes"])
    add_insns = zydis.decode_many(add_bytes, add_rva, max_insns=6)
    add_fp = fingerprint_window(add_insns, min_bytes=6)

    mid_rva = int(inspect["midRva"], 16)
    mid_bytes = bytes.fromhex(inspect["midBytes"])
    mid_insns = zydis.decode_many(mid_bytes, mid_rva, max_insns=20)
    mid_site = None
    for idx, ins in enumerate(mid_insns):
        if ins.is_ret and idx > 0:
            mid_site = mid_insns[idx - 1]
            break
    assert mid_site is not None, f"Could not find mid-hook site in {[i.text for i in mid_insns]}"
    mid_fp = fingerprint_window(mid_insns[mid_insns.index(mid_site) :], min_bytes=5)

    flag_rva = int(inspect["flagRva"], 16)
    flag_bytes = bytes.fromhex(inspect["flagBytes"])
    flag_insns = zydis.decode_many(flag_bytes, flag_rva, max_insns=16)
    flag_site = None
    for ins in flag_insns:
        if (
            ins.mnemonic == "mov"
            and len(ins.operands) == 2
            and ins.operands[0].type == OP_MEM
            and ins.operands[1].type == OP_IMM
            and ins.operands[1].imm_u64 == 0
            and ins.imm_size == 4
        ):
            flag_site = ins
            break
    assert flag_site is not None, f"Could not find flag store in {[i.text for i in flag_insns]}"
    repl_flag = bytearray(flag_site.raw)
    repl_flag[flag_site.imm_offset : flag_site.imm_offset + 4] = (1).to_bytes(4, "little")

    blk_reg_rva = int(inspect["blkRegRva"], 16)
    blk_reg_bytes = bytes.fromhex(inspect["blkRegBytes"])
    blk_reg_fp = fingerprint_window(zydis.decode_many(blk_reg_bytes, blk_reg_rva, max_insns=6), min_bytes=6)
    world_global_rva = int(inspect["worldGlobalRva"], 16)

    print("Auto-located test targets via Zydis:")
    print(f"  InlineHook : {hex(add_rva)} ({add_insns[0].text}) fp={add_fp}")
    print(f"  MidHook    : {hex(mid_site.addr)} ({mid_site.text}) fp={mid_fp}")
    print(f"  MemoryPatch: {hex(flag_site.addr)} ({flag_site.text}) {flag_site.raw.hex()} -> {repl_flag.hex()}")
    print(f"  BlkRegHook : {hex(blk_reg_rva)} fp={blk_reg_fp} (World={hex(world_global_rva)})")

    # Test 1: All three primitives active + hit telemetry + clean revert on shutdown
    manifest_ok = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {"id": "synth_inline", "tier": "P0", "kind": "synthetic_inline", "rva": hex(add_rva), "fingerprint": add_fp},
            {"id": "synth_mid", "tier": "P1", "kind": "synthetic_mid", "rva": hex(mid_site.addr), "fingerprint": mid_fp},
            {
                "id": "synth_patch",
                "tier": "P0",
                "kind": "memory_patch",
                "sites": [
                    {
                        "rva": hex(flag_site.addr),
                        "fingerprint": flag_site.raw.hex(),
                        "replacement": repl_flag.hex(),
                    }
                ],
            },
        ],
    }
    res, rep = run_host(host, dll, manifest_ok, "all")
    assert res["initOk"] is True, rep
    assert res["before"] == {"add": 7, "mid": 27, "flag": 0}, res
    assert res["during"] == {"add": 1007, "mid": 527, "flag": 1}, res
    assert res["after"] == {"add": 7, "mid": 27, "flag": 0}, res
    assert res["totalHits"] == 2, res
    assert rep["ok"] is True and all(m["state"] == "installed" for m in rep["modules"]), rep
    print("[PASS] Test 1: InlineHook + MidHook + MemoryPatch + Telemetry + Clean Revert")

    # Test 2: P1 fingerprint mismatch degrades gracefully while P0 stays active
    manifest_p1_degrade = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {"id": "synth_inline", "tier": "P0", "kind": "synthetic_inline", "rva": hex(add_rva), "fingerprint": add_fp},
            {"id": "synth_mid", "tier": "P1", "kind": "synthetic_mid", "rva": hex(mid_site.addr), "fingerprint": "deadbeef00"},
        ],
    }
    res, rep = run_host(host, dll, manifest_p1_degrade, "all")
    assert res["initOk"] is True, rep
    assert res["during"] == {"add": 1007, "mid": 27, "flag": 0}, res
    assert {m["id"]: m["state"] for m in rep["modules"]} == {"synth_inline": "installed", "synth_mid": "degraded"}, rep
    print("[PASS] Test 2: P1 Fingerprint Mismatch Gracefully Degrades (P0 Unaffected)")

    # Test 3: P0 fingerprint mismatch fails closed and rolls back earlier P0 hooks
    manifest_p0_fail = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {"id": "synth_inline", "tier": "P0", "kind": "synthetic_inline", "rva": hex(add_rva), "fingerprint": add_fp},
            {
                "id": "synth_patch",
                "tier": "P0",
                "kind": "memory_patch",
                "sites": [{"rva": hex(flag_site.addr), "fingerprint": "deadbeef" + "00" * (len(flag_site.raw) - 4), "replacement": repl_flag.hex()}],
            },
        ],
    }
    res, rep = run_host(host, dll, manifest_p0_fail, "all")
    assert res["initOk"] is False, rep
    assert res["during"] == {"add": 7, "mid": 27, "flag": 0}, f"Rollback failed: {res}"
    assert rep["ok"] is False, rep
    print("[PASS] Test 3: P0 Fingerprint Mismatch Fails Closed & Rolls Back Prior Hooks")

    # Test 4: SHA-256 target binding rejects mismatched binary
    manifest_bad_sha = {
        "target": {"name": "test_host.exe", "sha256": "0" * 64},
        "modules": [
            {"id": "synth_inline", "tier": "P0", "kind": "synthetic_inline", "rva": hex(add_rva), "fingerprint": add_fp},
        ],
    }
    res, rep = run_host(host, dll, manifest_bad_sha, "all")
    assert res["initOk"] is False and "SHA-256 mismatch" in rep["error"], rep
    assert res["during"] == {"add": 7, "mid": 27, "flag": 0}, res
    for invalid in ({}, {"sha256": None}, {"sha256": ""}, {"sha256": "x" * 64}):
        manifest = {**manifest_bad_sha, "target": {"name": "test_host.exe", **invalid}}
        res, rep = run_host(host, dll, manifest, "all")
        assert res["initOk"] is False and "target.sha256" in rep["error"], rep
    print("[PASS] Test 4: Target SHA-256 Binding Rejects Mismatched, Missing and Invalid Pins")

    # Test 5: tier=p0 skips P1 modules cleanly
    res, rep = run_host(host, dll, manifest_ok, "p0")
    assert res["initOk"] is True, rep
    assert res["during"] == {"add": 1007, "mid": 27, "flag": 1}, res
    assert {m["id"]: m["state"] for m in rep["modules"]} == {"synth_inline": "installed", "synth_mid": "skipped", "synth_patch": "installed"}, rep
    print("[PASS] Test 5: tier=p0 Mode Skips P1 Modules Cleanly")

    # Test 6: Complete .das layout query APIs + opt-in community user-skin toggle
    manifest_p1_bridge = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {
                "id": "unit_layout_and_enums",
                "tier": "P1",
                "kind": "layout",
                "enums": {"ID_MPSTATSCREEN": 0x78, "DR_LANDCRASH": 10, "DR_AIRCRASH": 12},
            },
            {
                "id": "das_vtables_and_ammo_pools",
                "tier": "P1",
                "kind": "layout",
                "vtables": {"plane": "0x6e4a6d0"},
                "ammoPools": {"shellAmmoNameMapRva": "0x7bbba80", "gunAmmoNameMapRva": "0x7bbbad0"},
            },
            {
                "id": "das_ballistics_and_offsets",
                "tier": "P1",
                "kind": "layout",
                "ballisticsGlobals": {"gravityRva": "0x7b21cf0", "polyXRva": "0x72b52d8"},
                "unitOffsets": {"army": "0xfb0", "playerNo": "0xfb8", "isAlive": "0xf30"},
            },
            {
                "id": "p1_community_user_skins",
                "tier": "P1",
                "kind": "memory_patch",
                "unitPlayerNoOffset": "0xfb8",
                "sites": [{"rva": hex(flag_site.addr), "fingerprint": flag_site.raw.hex(), "replacement": repl_flag.hex()}],
            },
        ],
    }
    res_off, rep_off = run_host(host, dll, manifest_p1_bridge, "all")
    assert res_off["initOk"] is True and res_off["during"]["flag"] == 0, res_off
    assert res_off["queried"] == {
        "army": 0xFB0,
        "isAlive": 0xF30,
        "planeVtbl": 0x6E4A6D0,
        "shellPool": 0x7BBBA80,
        "gravity": 0x7B21CF0,
        "mpstat": 0x78,
    }, res_off
    assert {m["id"]: m["state"] for m in rep_off["modules"]}["p1_community_user_skins"] == "skipped", rep_off

    res_on, rep_on = run_host(host, dll, manifest_p1_bridge, "all", env_extra={"WOP_ENABLE_USER_SKINS": "1"})
    assert res_on["initOk"] is True and res_on["during"]["flag"] == 1 and res_on["after"]["flag"] == 0, res_on
    assert {m["id"]: m["state"] for m in rep_on["modules"]}["p1_community_user_skins"] == "installed", rep_on
    print("[PASS] Test 6: Full .das Query APIs (Unit/Vtable/Pools/Ballistics/Enums) & Opt-in User-Skin Switch")

    # Test 7: Mode A suspended launch via wto_inject.exe (hooks active BEFORE main() + exit telemetry flush)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sym_path = tmp_dir / "symbols.json"
        rep_path = tmp_dir / "runtime-report.json"
        sym_path.write_text(json.dumps(manifest_ok, indent=2), encoding="utf-8")
        proc = subprocess.run(
            [
                str(injector),
                "--dll", str(dll),
                "--symbols", str(sym_path),
                "--report", str(rep_path),
                "--das-layout", str(tmp_dir / "das-layout.blk"),
                "--tier", "all",
                "--",
                str(host),
                "--injected-check",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert out["values"] == {"add": 1007, "mid": 527, "flag": 1}, out
        assert rep["ok"] is True and rep["isChildProcess"] is False, rep
        assert rep["childInheritHookActive"] is True, rep
        hits_by_id = {m["id"]: m["hitCount"] for m in rep["modules"]}
        assert hits_by_id["synth_inline"] == 1 and hits_by_id["synth_mid"] == 1, rep
    print("[PASS] Test 7: Mode A Suspended Injection via wto_inject.exe (Pre-main Activation + Exit Flush)")

    # Test 8: Mode A CreateProcessW Child Inheritance (simulating aces.exe self-restart / cefprocess.exe child)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sym_path = tmp_dir / "symbols.json"
        rep_path = tmp_dir / "parent-report.json"
        child_stdout = tmp_dir / "child-stdout.json"
        sym_path.write_text(json.dumps(manifest_ok, indent=2), encoding="utf-8")
        proc = subprocess.run(
            [
                str(injector),
                "--dll", str(dll),
                "--symbols", str(sym_path),
                "--report", str(rep_path),
                "--das-layout", str(tmp_dir / "das-layout.blk"),
                "--tier", "all",
                "--inherit-targets", "test_host.exe",
                "--",
                str(host),
                "--spawn-child",
                str(child_stdout),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        parent_out = json.loads(proc.stdout.strip())
        child_out = json.loads(child_stdout.read_text(encoding="utf-8").strip())
        parent_rep = json.loads(rep_path.read_text(encoding="utf-8"))
        child_rep_path = tmp_dir / f"parent-report-test_host-pid{parent_out['childPid']}.json"
        assert child_rep_path.is_file(), f"Expected child report {child_rep_path}, found {list(tmp_dir.iterdir())}"
        child_rep = json.loads(child_rep_path.read_text(encoding="utf-8"))

        assert parent_out["parentValues"] == {"add": 1007, "mid": 527, "flag": 1}, parent_out
        assert child_out["values"] == {"add": 1007, "mid": 527, "flag": 1}, child_out
        assert parent_rep["childInheritCount"] == 1, parent_rep
        assert child_rep["isChildProcess"] is True and child_rep["parentPid"] == parent_out["parentPid"], child_rep
        assert {m["id"]: m["hitCount"] for m in child_rep["modules"]}["synth_inline"] == 1, child_rep
    print("[PASS] Test 8: Mode A CreateProcessW Child-Process Suspended Inheritance & Isolated Child Report")

    # Test 9: Mode A Fail-Closed Before main() on P0 / SHA-256 mismatch
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sym_path = tmp_dir / "symbols-bad.json"
        rep_path = tmp_dir / "fail-report.json"
        marker_path = tmp_dir / "main-ran.txt"
        sym_path.write_text(json.dumps(manifest_bad_sha, indent=2), encoding="utf-8")
        proc = subprocess.run(
            [
                str(injector),
                "--dll", str(dll),
                "--symbols", str(sym_path),
                "--report", str(rep_path),
                "--das-layout", str(tmp_dir / "das-layout.blk"),
                "--tier", "all",
                "--",
                str(host),
                "--injected-check",
                "--marker",
                str(marker_path),
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 5, f"Expected fail-closed exit code 5, got {proc.returncode}: {proc.stderr}"
        assert not marker_path.exists(), "Target main() must NEVER execute when P0/SHA bootstrap fails!"
        fail_rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert fail_rep["ok"] is False and "SHA-256 mismatch" in fail_rep["error"], fail_rep
    print("[PASS] Test 9: Mode A Fail-Closed Terminates Suspended Target Before main() Runs")

    # Test 10: Real P1 blkGetters registrar bridge detour (get_local_attachables_profile_blk -> World->Econ->+0x160)
    manifest_blk_bridge = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {
                "id": "core_engine_globals",
                "tier": "P1",
                "kind": "layout",
                "gameModeAvailGlobalRva": hex(world_global_rva),
                "gameModeGlobalRva": hex(world_global_rva),
                "eventbusSendRva": hex(add_rva),
                "jsonValueDtorRva": hex(add_rva),
                "worldGlobalRva": hex(world_global_rva),
                "worldToEconContainerOffset": "0x3f0",
                "econContainerToStateOffset": "0x9a8",
                "econStateToRawProfileOffset": "0x3f650",
            },
            {
                "id": "p1_script_bridges_and_hud",
                "tier": "P1",
                "kind": "script_bridge",
                "blkGettersRegTargetRva": hex(blk_reg_rva),
                "blkGettersRegTargetFingerprint": blk_reg_fp,
                "localAttachablesOffset": "0x160",
            },
        ],
    }
    res_blk, rep_blk = run_host(host, dll, manifest_blk_bridge, "all")
    assert res_blk["initOk"] is True, rep_blk
    assert res_blk["attachablesBridge"] == {
        "registeredName": "get_local_attachables_profile_blk",
        "magic": 0xCAFEBABE,
    }, res_blk
    blk_mod = next(m for m in rep_blk["modules"] if m["id"] == "p1_script_bridges_and_hud")
    assert blk_mod["state"] == "installed" and blk_mod["hitCount"] == 1, blk_mod
    print("[PASS] Test 10: Real P1 blkGetters Registrar Bridge (get_local_attachables_profile_blk -> 0xCAFEBABE)")

    # Test 11: Real .das DataBlock Runtime Bridge (wto-das-layout.blk pre-main write, live PE/ASLR parity,
    #          Dagor StrictDialect validation, tier=p0 unready flag, fail-closed stale purge, WtoWriteDasLayoutBlk)
    manifest_das_blk = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {"id": "synth_inline", "tier": "P0", "kind": "synthetic_inline", "rva": hex(add_rva), "fingerprint": add_fp},
            {
                "id": "core_engine_globals",
                "tier": "P1",
                "kind": "layout",
                "gameModeAvailGlobalRva": hex(world_global_rva),
                "gameModeGlobalRva": hex(world_global_rva),
                "eventbusSendRva": hex(add_rva),
                "jsonValueDtorRva": hex(add_rva),
                "worldGlobalRva": hex(world_global_rva),
                "hudGlobalRva": hex(world_global_rva),
                "worldToEconContainerOffset": "0x3f0",
                "econContainerToStateOffset": "0x9a8",
                "econStateToRawProfileOffset": "0x3f650",
            },
            {
                "id": "unit_layout_and_enums",
                "tier": "P1",
                "kind": "layout",
                "enums": {"ID_MPSTATSCREEN": 0x78, "ID_ACTION_BAR_ITEM_9": 0xEF, "DR_LANDCRASH": 10, "DR_AIRCRASH": 12},
            },
            {
                "id": "das_vtables_and_ammo_pools",
                "tier": "P1",
                "kind": "layout",
                "vtables": {
                    "plane": "0x6e4a6d0",
                    "ship": "0x6d73d50",
                    "tankBase": "0x6d71e10",
                    "tank0": "0x6d71e10",
                    "tank1": "0x6d72870",
                    "weaponController": "0x6cba8e0",
                    "guidedProps": "0x6d82c60",
                },
                "groundVtableCount": 2,
                "groundPartDamageSlotOffset": "0x278",
                "groundPartDamageFnRva": "0x42d320",
                "ammoPools": {"shellAmmoNameMapRva": "0x7bbba80", "gunAmmoNameMapRva": "0x7bbbad0"},
                "ammoMapOffsets": {
                    "ammoMapEntriesOffset": "0x18",
                    "ammoMapCountOffset": "0x20",
                    "ammoMapLastPageOffset": "0x28",
                    "ammoMapPagesOffset": "0x38",
                    "ammoMapPageCountOffset": "0x40",
                    "ammoMapPageShiftOffset": "0x4a",
                },
            },
            {
                "id": "das_ballistics_and_offsets",
                "tier": "P1",
                "kind": "layout",
                "ballisticsGlobals": {
                    "gravityRva": "0x7b21cf0",
                    "seaDensityRva": "0x7b21cfc",
                    "densityCapRva": "0x7b21d00",
                    "polyXRva": "0x72b52d8",
                    "polyYRva": "0x72b52dc",
                    "polyZRva": "0x72b52e0",
                    "polyWRva": "0x72b52e4",
                },
                "unitOffsets": {
                    "getEid": "0x88",
                    "army": "0xfb8",
                    "isAlive": "0xf30",
                    "severeData": "0x6b0",
                    "severeOwner": "0x6c0",
                    "deathData": "0x19e8",
                    "deathOwner": "0x19f8",
                },
            },
            {
                "id": "das_extended_layouts",
                "tier": "P1",
                "kind": "layout",
                "vtables": {
                    "radar": "0x6c1bdc0",
                    "rwrReceiver": "0x6c1c2a0",
                    "guidedLock": "0x6c228a0",
                },
                "unitOffsets": {
                    "nativeId": "0x8",
                    "aiPilot": "0x3968",
                    "sensorSystem": "0x1658",
                    "bombFlightTimeMode": "0xae8",
                },
                "structOffsets": {
                    "offenderFlagsOffset": "0x18",
                    "offenderShellNameIndexOffset": "0x84",
                    "offenderGunNameIndexOffset": "0x88",
                    "offenderGunAmmoMask": "0x40000",
                    "shellOffenderDataOffset": "0x518",
                    "shellGuidanceOffset": "0x710",
                    "guidanceTargetTypeOffset": "0x80",
                    "guidanceTargetCodeOffset": "0x84",
                    "fmCmTriggerOffset": "0xa763",
                    "fmCmCombinedControlOffset": "0x427c",
                    "fmCmFlareControlOffset": "0x42a8",
                    "fmCmChaffControlOffset": "0x42ac",
                    "sensorGroupsBeginOffset": "0xf8",
                    "sensorGroupsEndOffset": "0x100",
                    "sensorDisabledOffset": "0x34",
                    "radarDefinitionOffset": "0x38",
                    "radarSelectedSetOffset": "0x80",
                    "radarStatesPtrOffset": "0x88",
                    "radarStateCountOffset": "0x98",
                    "radarDefSetsPtrOffset": "0x1c8",
                    "radarDefSetCountOffset": "0x1d8",
                    "radarDefSetStride": "0x28",
                    "rwrDisabledOffset": "0x34",
                    "rwrCountOffset": "0x40",
                    "rwrRecordsOffset": "0x44",
                    "rwrRecordStride": "0x44",
                    "rwrPriorityOffset": "0x488",
                    "rwrRecordLastSeenOffset": "0xc",
                    "rwrRecordLocalDirOffset": "0x10",
                    "rwrRecordTrackOffset": "0x2c",
                    "rwrRecordLaunchOffset": "0x2d",
                    "rwrRecordEnemyOffset": "0x34",
                    "rwrRecordDistanceOffset": "0x38",
                    "wcGuidedTableMode": "0x1",
                    "wcGuidedRecordOffset": "0x0",
                    "wcGuidedTablePtrOffset": "0x1370",
                    "wcGuidedTableCountOffset": "0x1378",
                    "wcGuidedRecordStride": "0x58",
                    "wcGuidedTriggerOffset": "0xc",
                    "wcGuidedRackOffset": "0x10",
                    "wcBombFuseModeOffset": "0xe1",
                    "guidedLockStateOffset": "0x3c",
                    "guidedLockPropertiesOffset": "0x50",
                    "guidedLockPointOffset": "0x60",
                    "guidedPropsCompatibleOffset": "0x3a",
                    "pilotTargetUnitOffset": "0x688",
                    "pilotBehTreeNameOffset": "0x580",
                    "bulletPropsSpeedOffset": "0x20",
                    "flightCameraSubtypeOffset": "0x44",
                },
            },
        ],
    }
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sym_path = tmp_dir / "symbols-das.json"
        rep_path = tmp_dir / "das-report.json"
        das_blk = tmp_dir / "offline-native" / "wto-das-layout.blk"
        sym_path.write_text(json.dumps(manifest_das_blk, indent=2), encoding="utf-8")

        # 11a: Mode A pre-main injection writes wto-das-layout.blk matching live ASLR imageBase & PE headers
        proc = subprocess.run(
            [
                str(injector),
                "--dll", str(dll),
                "--symbols", str(sym_path),
                "--report", str(rep_path),
                "--das-layout", str(das_blk),
                "--tier", "all",
                "--",
                str(host),
                "--injected-check",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        assert das_blk.is_file(), "wto-das-layout.blk was not created before main()"
        assert rep["dasLayoutWritten"] is True and Path(rep["dasLayoutPath"]) == das_blk, rep

        parsed = parse_strict_blk(das_blk.read_text(encoding="utf-8"))
        parity_errs = validate_blk_against_symbols(parsed, manifest_das_blk)
        assert not parity_errs, f"BLK/symbols parity errors: {parity_errs}"
        assert parsed["ready"] is True and parsed["peValid"] is True, parsed
        assert parsed["pid"] == out["pid"], (parsed["pid"], out["pid"])
        assert parsed["imageBase"] == out["imageBase"], (parsed["imageBase"], out["imageBase"])
        assert parsed["peELfanew"] == out["peELfanew"], (parsed["peELfanew"], out["peELfanew"])
        assert parsed["peTimeDateStamp"] == out["peTimeDateStamp"], (parsed["peTimeDateStamp"], out["peTimeDateStamp"])
        assert parsed["peSizeOfImage"] == out["peSizeOfImage"], (parsed["peSizeOfImage"], out["peSizeOfImage"])
        assert parsed["moduleSha256"] == host_sha, parsed["moduleSha256"]
        assert parsed["vtables"]["tank1"] == 0x6D72870, parsed["vtables"]
        assert parsed["vtables"]["groundPartDamageFn"] == 0x42D320, parsed["vtables"]
        assert parsed["vtables"]["radar"] == 0x6C1BDC0, parsed["vtables"]
        assert parsed["vtables"]["rwrReceiver"] == 0x6C1C2A0, parsed["vtables"]
        assert parsed["vtables"]["guidedLock"] == 0x6C228A0, parsed["vtables"]
        assert parsed["unitOffsets"]["aiPilot"] == 0x3968, parsed["unitOffsets"]
        assert parsed["unitOffsets"]["sensorSystem"] == 0x1658, parsed["unitOffsets"]
        assert parsed["unitOffsets"]["bombFlightTimeMode"] == 0xAE8, parsed["unitOffsets"]
        assert parsed["ballistics"]["polyW"] == 0x72B52E4, parsed["ballistics"]
        assert parsed["globals"]["groundPartDamageSlotOffset"] == 0x278, parsed["globals"]
        assert parsed["globals"]["shellGuidanceOffset"] == 0x710, parsed["globals"]
        assert parsed["globals"]["fmCmTriggerOffset"] == 0xA763, parsed["globals"]
        assert parsed["globals"]["wcGuidedTableMode"] == 1, parsed["globals"]
        assert parsed["globals"]["flightCameraSubtypeOffset"] == 0x44, parsed["globals"]

        # 11b: tier=p0 skips P1 layout modules -> writes ready:b=no so .das fails closed
        p0_blk = tmp_dir / "p0-layout.blk"
        subprocess.run(
            [
                str(injector),
                "--dll", str(dll),
                "--symbols", str(sym_path),
                "--report", str(tmp_dir / "p0-report.json"),
                "--das-layout", str(p0_blk),
                "--tier", "p0",
                "--",
                str(host),
                "--injected-check",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        p0_parsed = parse_strict_blk(p0_blk.read_text(encoding="utf-8"))
        assert p0_parsed["ready"] is False and p0_parsed["tier"] == "p0", p0_parsed

        # 11c: Fail-closed SHA mismatch purges any pre-existing stale wto-das-layout.blk before exit
        stale_blk = tmp_dir / "stale-layout.blk"
        stale_blk.write_text("schemaVersion:i=1\nready:b=yes\n", encoding="utf-8")
        bad_sym = tmp_dir / "bad-sym.json"
        bad_sym.write_text(json.dumps(manifest_bad_sha, indent=2), encoding="utf-8")
        bad_proc = subprocess.run(
            [
                str(injector),
                "--dll", str(dll),
                "--symbols", str(bad_sym),
                "--report", str(tmp_dir / "bad-rep.json"),
                "--das-layout", str(stale_blk),
                "--tier", "all",
                "--",
                str(host),
                "--injected-check",
            ],
            capture_output=True,
            text=True,
        )
        assert bad_proc.returncode == 5, bad_proc.returncode
        assert not stale_blk.exists(), "Stale wto-das-layout.blk must be deleted on fail-closed bootstrap error!"

        # 11d: Explicit WtoWriteDasLayoutBlk export + daScript bridge source invariants
        exp_blk = tmp_dir / "exported.blk"
        res_exp, _ = run_host(host, dll, manifest_das_blk, "all", env_extra={"WOP_TEST_EXPORT_BLK": str(exp_blk)})
        assert res_exp["initOk"] is True and res_exp["writeBlkOk"] == 1 and exp_blk.is_file(), res_exp
        exp_parsed = parse_strict_blk(exp_blk.read_text(encoding="utf-8"))
        assert exp_parsed["unitOffsets"]["army"] == res_exp["queried"]["army"], (exp_parsed, res_exp)
        assert exp_parsed["vtables"]["plane"] == res_exp["queried"]["planeVtbl"], (exp_parsed, res_exp)
        assert exp_parsed["ammoPools"]["shell"] == res_exp["queried"]["shellPool"], (exp_parsed, res_exp)
        assert exp_parsed["ballistics"]["gravity"] == res_exp["queried"]["gravity"], (exp_parsed, res_exp)
        assert exp_parsed["enums"]["ID_MPSTATSCREEN"] == res_exp["queried"]["mpstat"], (exp_parsed, res_exp)

        bridge_errs = check_bridge_files(ROOT / "WOP" / "tools" / "das_bridge")
        assert not bridge_errs, f"daScript bridge source checks failed: {bridge_errs}"
    print("[PASS] Test 11: Real .das DataBlock Runtime Bridge (Pre-main Write, Live PE/ASLR, tier=p0, Fail-Closed Purge, C ABI Parity)")

    # Test 12: Dynamic P1 Hook Verification (zero hardcoded offsets, zero fixed regs, zero stack-offset reads,
    #          plus fail-closed P1 degradation when required auto-derived fields are omitted)
    bomb_dmg_rva = int(inspect["bombDmgRva"], 16)
    bomb_dmg_fp = fingerprint_window(zydis.decode_many(bytes.fromhex(inspect["bombDmgBytes"]), bomb_dmg_rva, max_insns=6), min_bytes=6)
    nuke_entry_rva = int(inspect["nukeEntryRva"], 16)
    nuke_entry_fp = fingerprint_window(zydis.decode_many(bytes.fromhex(inspect["nukeEntryBytes"]), nuke_entry_rva, max_insns=6), min_bytes=6)
    nuke_gate_rva = int(inspect["nukeGateRva"], 16)
    nuke_gate_fp = fingerprint_window(zydis.decode_many(bytes.fromhex(inspect["nukeGateBytes"]), nuke_gate_rva, max_insns=6), min_bytes=6)
    nuke_obs_rva = int(inspect["nukeObsRva"], 16)
    nuke_obs_fp = fingerprint_window(zydis.decode_many(bytes.fromhex(inspect["nukeObsBytes"]), nuke_obs_rva, max_insns=6), min_bytes=6)
    air_crash_rva = int(inspect["airCrashRva"], 16)
    air_crash_fp = fingerprint_window(zydis.decode_many(bytes.fromhex(inspect["airCrashBytes"]), air_crash_rva, max_insns=6), min_bytes=6)

    manifest_p1_dynamic = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {
                "id": "core_engine_globals",
                "tier": "P1",
                "kind": "layout",
                "gameModeAvailGlobalRva": inspect["gmAvailRva"],
                "gameModeGlobalRva": inspect["gmRva"],
                "eventbusSendRva": inspect["eventbusRva"],
                "jsonValueDtorRva": inspect["jsonDtorRva"],
                "worldGlobalRva": inspect["worldGlobalRva"],
                "hudGlobalRva": inspect["hudGlobalRva"],
                "hudMissionResultDelayOffset": "0x124",
                "worldToEconContainerOffset": "0x3f0",
                "econContainerToStateOffset": "0x9a8",
                "econStateToRawProfileOffset": "0x3f650",
            },
            {
                "id": "unit_layout_and_enums",
                "tier": "P1",
                "kind": "layout",
                "unitEidOffset": "0x9c",
                "enums": {"DR_LANDCRASH": 10, "DR_AIRCRASH": 12, "ID_MPSTATSCREEN": 0x78, "ID_ACTION_BAR_ITEM_9": 0xEF},
            },
            {
                "id": "p1_net_session_and_death_guard",
                "tier": "P1",
                "kind": "mid_hook",
                "netSessionGlobalRva": inspect["netSessionRva"],
                "sites": [
                    {"name": "death_guard_0", "rva": hex(mid_site.addr), "cleanupRva": hex(mid_site.addr), "fingerprint": mid_fp},
                    {"name": "death_guard_1", "rva": hex(add_rva), "cleanupRva": hex(add_rva), "fingerprint": add_fp},
                ],
            },
            {
                "id": "p1_air_crash_candidate",
                "tier": "P1",
                "kind": "mid_hook",
                "rva": hex(air_crash_rva),
                "fingerprint": air_crash_fp,
                "unitReg": "rcx",
                "unitEidOffset": "0x9c",
                "unitArmyOffset": "0x170",
                "unitReasonInnerOffset": "0x150",
            },
            {
                "id": "p1_community_user_skins",
                "tier": "P1",
                "kind": "memory_patch",
                "unitPlayerNoOffset": "0x178",
                "sites": [{"rva": hex(flag_site.addr), "fingerprint": flag_site.raw.hex(), "replacement": repl_flag.hex()}],
            },
            {
                "id": "p1_nuclear_detonation",
                "tier": "P1",
                "kind": "hybrid_hook",
                "entryRva": hex(nuke_entry_rva),
                "entryFingerprint": nuke_entry_fp,
                "originArgIndex": 2,
                "bombFlagsArgIndex": 5,
                "rva": hex(nuke_gate_rva),
                "fingerprint": nuke_gate_fp,
                "alreadyPatched": False,
                "gateFlagReg": "rdx",
                "gateSeqObjReg": "rcx",
                "nukeSeqOffset": "0x244",
                "observerRva": hex(nuke_obs_rva),
                "observerFingerprint": nuke_obs_fp,
                "hudMissionResultDelayOffset": "0x124",
                "offenderEidOffset": "0x28",
                "offenderArmyOffset": "0x34",
            },
            {
                "id": "p1_bombing_credit",
                "tier": "P1",
                "kind": "inline_hook",
                "rva": hex(bomb_dmg_rva),
                "fingerprint": bomb_dmg_fp,
                "zoneHpOffset": "0x110",
                "zoneMaxHpOffset": "0x114",
                "zoneTeamOffset": "0x94",
                "offenderEidOffset": "0x28",
                "offenderArmyOffset": "0x34",
            },
        ],
    }

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sym_path = tmp_dir / "p1-dyn.json"
        rep_path = tmp_dir / "p1-dyn-report.json"
        sym_path.write_text(json.dumps(manifest_p1_dynamic, indent=2), encoding="utf-8")
        proc = subprocess.run(
            [str(host), "--p1-dynamic-test", str(dll), str(sym_path), str(rep_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        dyn_out = json.loads(proc.stdout.strip())
        dyn_rep = json.loads(rep_path.read_text(encoding="utf-8"))

        assert dyn_out["initOk"] is True, dyn_rep
        assert dyn_rep["ok"] is True, dyn_rep
        assert dyn_out["nukeRet"] == 0xBEEF, dyn_out
        assert dyn_out["postTlsGate"] == 0, f"Nuclear TLS guard did not unwind: {dyn_out}"
        assert dyn_out["hudDelayAfter"] == 0, f"HUD missionResultDelayUntil (+0x124) was not cleared: {dyn_out}"
        assert dyn_out["queriedArmy"] == 0x170 and dyn_out["queriedPlayerNo"] == 0x178, dyn_out

        evts = dyn_out["events"]
        assert len(evts) == 21 and dyn_out['jsonDtorCalls'] == 21, dyn_out
        for offset, expected in ((0, 0.2), (9, -0.3)):
            group = evts[offset:offset+9]
            assert all(not ev['isDouble'] for ev in group)
            assert group[-1]['name'] == 'WTOFFLINE_BH2_commit_00012345'
            word = 0
            check = 1 ^ 2 ^ 3 ^ 4 ^ 5
            for idx, ev in enumerate(group[:8]):
                prefix, digit = ev['name'].rsplit('_', 1)
                assert prefix == f'WTOFFLINE_BH2_{idx}' and 0 <= int(digit) <= 15
                check ^= int(digit)
                if idx < 7:
                    word |= int(digit) << (4*idx)
            assert check == 0
            decoded = (word & 0x7ffffff) / 1e8 * (-1 if word & 0x8000000 else 1)
            assert abs(decoded - expected) < 1e-5
        assert [e['name'] for e in evts[18:]] == ['WTOFFLINE_NuclearOwner_00012345', 'WTOFFLINE_NuclearDetonatedArmy1', 'WTOFFLINE_AirCrash_00077777']
        assert not any(e['isDouble'] for e in evts[18:])

        # 12b: Fail-closed P1 degradation when required auto-derived reg/offset/ABI fields are omitted
        manifest_missing_meta = {
            "target": {"name": "test_host.exe", "sha256": host_sha},
            "modules": [
                {"id": "synth_inline", "tier": "P0", "kind": "synthetic_inline", "rva": hex(add_rva), "fingerprint": add_fp},
                {
                    "id": "p1_air_crash_candidate",
                    "tier": "P1",
                    "kind": "mid_hook",
                    "rva": hex(air_crash_rva),
                    "fingerprint": air_crash_fp,
                    "unitReasonInnerOffset": "0x150",
                },
                {
                    "id": "p1_air_damage_eligibility",
                    "tier": "P1",
                    "kind": "mid_hook",
                    "sites": [
                        {"name": "g0", "rva": hex(mid_site.addr), "passRva": hex(mid_site.addr), "fingerprint": mid_fp},
                        {"name": "g1", "rva": hex(nuke_gate_rva), "passRva": hex(nuke_gate_rva), "fingerprint": nuke_gate_fp},
                    ],
                },
                {
                    "id": "p1_nuclear_detonation",
                    "tier": "P1",
                    "kind": "hybrid_hook",
                    "rva": hex(nuke_gate_rva),
                    "fingerprint": nuke_gate_fp,
                    "nukeSeqOffset": "0x244",
                    "bombFlagsStackOffset": "0x328",
                },
                {
                    "id": "p1_protection_analysis",
                    "tier": "P1",
                    "kind": "mid_hook",
                    "rva": hex(nuke_obs_rva),
                    "passRva": hex(nuke_obs_rva),
                    "fingerprint": nuke_obs_fp,
                    "fieldOffset": "0x400",
                    "expectedValue": 1,
                },
                {
                    "id": "p1_bombing_credit",
                    "tier": "P1",
                    "kind": "inline_hook",
                    "rva": hex(bomb_dmg_rva),
                    "fingerprint": bomb_dmg_fp,
                    "zoneHpOffset": "0x110",
                    "zoneMaxHpOffset": "0x114",
                },
            ],
        }
        res_deg, rep_deg = run_host(host, dll, manifest_missing_meta, "all")
        assert res_deg["initOk"] is True and res_deg["during"]["add"] == 1007, (res_deg, rep_deg)
        deg_states = {m["id"]: m["state"] for m in rep_deg["modules"]}
        assert deg_states == {
            "synth_inline": "installed",
            "p1_air_crash_candidate": "degraded",
            "p1_air_damage_eligibility": "degraded",
            "p1_nuclear_detonation": "degraded",
            "p1_protection_analysis": "degraded",
            "p1_bombing_credit": "degraded",
        }, rep_deg
    print("[PASS] Test 12: Dynamic P1 Hooks (Non-Default Offsets/Regs, Zero Stack Offsets, Bombing InlineHook, Fail-Closed Degradation)")

    valid_site = manifest_ok["modules"][2]["sites"][0]
    partial = {
        "target": manifest_ok["target"],
        "modules": [
            manifest_ok["modules"][0],
            {"id": "p1_community_user_skins", "tier": "P1", "kind": "memory_patch",
             "sites": [valid_site, {**valid_site, "rva": "invalid"}]},
        ],
    }
    res, rep = run_host(host, dll, partial, "all", env_extra={"WOP_ENABLE_USER_SKINS": "1"})
    assert res["initOk"] is True and res["during"] == {"add": 1007, "mid": 27, "flag": 0}, (res, rep)
    module = rep["modules"][1]
    assert module["state"] == "degraded" and "installation exception" in module["detail"], module
    print("[PASS] Test 13: Invalid P1 Manifest Reverts Its Partial Modification")

    import struct
    code_rva, target_rva = 0x1000, 0x2000
    code = b"".join(b"\xe8" + struct.pack("<i", target_rva - (code_rva + 5 * (i + 1))) for i in range(10))
    normal = zydis.find_rip_xrefs(code, code_rva, [target_rva])
    limited = zydis.find_rip_xrefs(code, code_rva, [target_rva], max_hits=1)
    assert len(normal) == 10 and limited == normal, (normal, limited)
    print("[PASS] Test 14: Zydis Reference Scan Safely Expands a Small Output Buffer")

    # Test 15: Mode A CreateProcessA child inheritance (ANSI API path)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sym_path = tmp_dir / "symbols.json"
        rep_path = tmp_dir / "parent-ansi-report.json"
        child_stdout = tmp_dir / "child-ansi-stdout.json"
        sym_path.write_text(json.dumps(manifest_ok, indent=2), encoding="utf-8")
        proc = subprocess.run(
            [
                str(injector),
                "--dll", str(dll),
                "--symbols", str(sym_path),
                "--report", str(rep_path),
                "--das-layout", str(tmp_dir / "das-layout.blk"),
                "--tier", "all",
                "--inherit-targets", "test_host.exe",
                "--",
                str(host),
                "--spawn-child",
                str(child_stdout),
                "--ansi",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        parent_out = json.loads(proc.stdout.strip())
        child_out = json.loads(child_stdout.read_text(encoding="utf-8").strip())
        parent_rep = json.loads(rep_path.read_text(encoding="utf-8"))
        child_rep_path = tmp_dir / f"parent-ansi-report-test_host-pid{parent_out['childPid']}.json"
        assert child_rep_path.is_file(), f"Expected ANSI child report {child_rep_path}"
        child_rep = json.loads(child_rep_path.read_text(encoding="utf-8"))
        assert child_out["values"] == {"add": 1007, "mid": 527, "flag": 1}, child_out
        assert parent_rep["childInheritCount"] == 1, parent_rep
        assert child_rep["isChildProcess"] is True and child_rep["parentPid"] == parent_out["parentPid"], child_rep
    print("[PASS] Test 15: Mode A CreateProcessA Child-Process Suspended Inheritance")

    # Test 16: Mode A custom lpEnvironment (both ANSI & Unicode) preserves caller vars and merges WOP_HOOK_*
    for flag, expected_val in (("--custom-env-ansi", "preserved_ansi"), ("--custom-env-unicode", "preserved_unicode")):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            sym_path = tmp_dir / "symbols.json"
            rep_path = tmp_dir / "parent-env-report.json"
            child_stdout = tmp_dir / "child-env-stdout.json"
            sym_path.write_text(json.dumps(manifest_ok, indent=2), encoding="utf-8")
            proc = subprocess.run(
                [
                    str(injector),
                    "--dll", str(dll),
                    "--symbols", str(sym_path),
                    "--report", str(rep_path),
                    "--das-layout", str(tmp_dir / "das-layout.blk"),
                    "--tier", "all",
                    "--inherit-targets", "test_host.exe",
                    "--",
                    str(host),
                    "--spawn-child",
                    str(child_stdout),
                    flag,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            parent_out = json.loads(proc.stdout.strip())
            child_out = json.loads(child_stdout.read_text(encoding="utf-8").strip())
            child_rep_path = tmp_dir / f"parent-env-report-test_host-pid{parent_out['childPid']}.json"
            assert child_rep_path.is_file(), f"Expected custom-env child report {child_rep_path}"
            child_rep = json.loads(child_rep_path.read_text(encoding="utf-8"))
            assert child_out["values"] == {"add": 1007, "mid": 527, "flag": 1}, (flag, child_out)
            assert child_out["customEnv"] == expected_val, (flag, child_out)
            assert child_rep["isChildProcess"] is True and child_rep["parentPid"] == parent_out["parentPid"], child_rep
    print("[PASS] Test 16: Mode A Custom ANSI & Unicode lpEnvironment Merge Preserves Caller & WOP_HOOK_* Vars")

    # Test 17: p1_respawn_map_selection (3-gate MidHook install, partial-failure rollback, and already_patched path)
    manifest_respawn_ok = {
        "target": {"name": "test_host.exe", "sha256": host_sha},
        "modules": [
            {"id": "synth_inline", "tier": "P0", "kind": "synthetic_inline", "rva": hex(add_rva), "fingerprint": add_fp},
            {
                "id": "core_engine_globals",
                "tier": "P1",
                "kind": "layout",
                "gameModeAvailGlobalRva": inspect["gmAvailRva"],
                "gameModeGlobalRva": inspect["gmRva"],
                "eventbusSendRva": inspect["eventbusRva"],
                "jsonValueDtorRva": inspect["jsonDtorRva"],
            },
            {
                "id": "p1_net_session_and_death_guard",
                "tier": "P1",
                "kind": "mid_hook",
                "netSessionGlobalRva": inspect["netSessionRva"],
                "sites": [
                    {"name": "death_guard_0", "rva": hex(nuke_entry_rva), "cleanupRva": hex(nuke_entry_rva), "fingerprint": nuke_entry_fp},
                    {"name": "death_guard_1", "rva": hex(bomb_dmg_rva), "cleanupRva": hex(bomb_dmg_rva), "fingerprint": bomb_dmg_fp},
                ],
            },
            {
                "id": "p1_respawn_map_selection",
                "tier": "P1",
                "kind": "mid_hook",
                "selectGate": {"name": "select_respawn_base_gate", "rva": hex(air_crash_rva), "passRva": hex(air_crash_rva), "fingerprint": air_crash_fp, "alreadyPatched": False},
                "painterGates": [
                    {"name": "painter_gate_0", "rva": hex(nuke_gate_rva), "passRva": hex(nuke_gate_rva), "fingerprint": nuke_gate_fp, "alreadyPatched": False},
                    {"name": "painter_gate_1", "rva": hex(nuke_obs_rva), "passRva": hex(nuke_obs_rva), "fingerprint": nuke_obs_fp, "alreadyPatched": False},
                ],
            },
        ],
    }
    res_rm, rep_rm = run_host(host, dll, manifest_respawn_ok, "all")
    assert res_rm["initOk"] is True, rep_rm
    rm_mod = next(m for m in rep_rm["modules"] if m["id"] == "p1_respawn_map_selection")
    assert rm_mod["state"] == "installed" and len(rm_mod["hookRvas"]) == 3, rm_mod

    # 17b: Partial failure on painter_gate_1 cleanly degrades & rolls back selectGate + painter_gate_0
    manifest_respawn_bad = json.loads(json.dumps(manifest_respawn_ok))
    manifest_respawn_bad["modules"][3]["painterGates"][1]["fingerprint"] = "deadbeef00"
    res_rm_bad, rep_rm_bad = run_host(host, dll, manifest_respawn_bad, "all")
    assert res_rm_bad["initOk"] is True, rep_rm_bad
    rm_bad_mod = next(m for m in rep_rm_bad["modules"] if m["id"] == "p1_respawn_map_selection")
    assert rm_bad_mod["state"] == "degraded" and rm_bad_mod["hookRvas"] == [], rm_bad_mod

    # 17c: Pre-patched binary (like WOP 2.61.0.11) reports already_patched cleanly
    manifest_respawn_pre = json.loads(json.dumps(manifest_respawn_ok))
    manifest_respawn_pre["modules"][3]["selectGate"] = None
    for pg in manifest_respawn_pre["modules"][3]["painterGates"]:
        pg["alreadyPatched"] = True
    res_rm_pre, rep_rm_pre = run_host(host, dll, manifest_respawn_pre, "all")
    assert res_rm_pre["initOk"] is True, rep_rm_pre
    rm_pre_mod = next(m for m in rep_rm_pre["modules"] if m["id"] == "p1_respawn_map_selection")
    assert rm_pre_mod["state"] == "already_patched" and rm_pre_mod["hookRvas"] == [], rm_pre_mod
    print("[PASS] Test 17: P1 Respawn Map Selection (3-Gate MidHook Install, Rollback & Pre-Patched Handling)")

    print("ALL 17 NATIVE RUNTIME, MODE A INJECTION & .DAS BRIDGE TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
