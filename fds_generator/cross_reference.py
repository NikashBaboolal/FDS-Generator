"""Config-driven cross-referencing and engineering FDS specification synthesizer."""

from __future__ import annotations

import re
from typing import Dict, List, Tuple

from .config import ProjectConfig
from .ingest_manual import ManualData
from .models import (
    AlarmLimitRow,
    ConsolidatedLoop,
    LoopArchetype,
    PIDSheet,
    RailSignal,
    StateAlarmRow,
)


def _fmt_sheet_list(sheets: List[int], total: int) -> str:
    if not sheets:
        return "Sheet 1"
    if len(sheets) == 1:
        return f"Sheet {sheets[0]} / {total}"
    if sheets == list(range(sheets[0], sheets[-1] + 1)):
        return f"Sheets {sheets[0]}–{sheets[-1]} / {total}"
    return f"Sheets {', '.join(str(s) for s in sheets)} / {total}"


def _format_xref(
    sig: RailSignal,
    loop_desc_lookup: Dict[str, str],
    draw_no_to_fcd: Dict[str, str],
) -> str:
    target_tag = sig.ref_tag or sig.tag
    base = sig.format_text()
    if sig.ref_draw_no:
        fcd = draw_no_to_fcd.get(sig.ref_draw_no, sig.ref_draw_no)
        desc = loop_desc_lookup.get(target_tag, "")
        if desc and desc not in base:
            base = f"{base} — {desc} [{fcd}]"
        elif fcd != sig.ref_draw_no:
            base = f"{base} [{fcd}]"
    return base


def _extract_limits_and_alarms(
    loop: ConsolidatedLoop,
) -> Tuple[List[AlarmLimitRow], List[StateAlarmRow], List[Tuple[str, str]]]:
    limits: List[AlarmLimitRow] = []
    states: List[StateAlarmRow] = []
    v_delays: List[Tuple[str, str]] = []

    seen_limits = set()
    for sh in loop.raw_sheets:
        pins = sh.pin_values
        fb_list = sh.function_blocks
        hyst = pins.get("AHYS") or pins.get("IL_HYST") or pins.get("IL_HYS") or "Default"

        ainds = [
            ("HH Alarm", "MVHH", "DELAY_HH", "AHH", "AIND" if "AIND" in fb_list else ("PID" if "PID" in fb_list else sh.function_code)),
            ("H Alarm", "MVH", "DELAY_H", "AH", "AIND" if "AIND" in fb_list else ("PID" if "PID" in fb_list else sh.function_code)),
            ("L Alarm", "MVL", "DELAY_L", "AL", "AIND" if "AIND" in fb_list else ("PID" if "PID" in fb_list else sh.function_code)),
            ("LL Alarm", "MVLL", "DELAY_LL", "ALL", "AIND" if "AIND" in fb_list else ("PID" if "PID" in fb_list else sh.function_code)),
        ]
        for lbl, vpin, dpin, apin, blk in ainds:
            if vpin in pins:
                key = (lbl, pins[vpin], blk)
                if key not in seen_limits:
                    seen_limits.add(key)
                    limits.append(
                        AlarmLimitRow(
                            limit=lbl,
                            value=pins[vpin],
                            hysteresis=hyst,
                            alarm="Yes" if (apin in sh.hmi_alarms or apin in pins or "AIND" in fb_list) else "HMI / Status",
                            delay=pins.get(dpin, "0 s"),
                            block=blk or "AIND",
                        )
                    )

        il_hyst = pins.get("IL_HYST") or pins.get("IL_HYS") or hyst
        interls = [
            ("HH Interlock", "IL_HH", "DELAY_HH"),
            ("H Interlock", "IL_H", "DELAY_H"),
            ("L Interlock", "IL_L", "DELAY_L"),
            ("LL Interlock", "IL_LL", "DELAY_LL"),
            ("HH Reset Limit", "RL_HH", "DELAY_HH"),
            ("H Reset Limit", "RL_H", "DELAY_H"),
            ("L Reset Limit", "RL_L", "DELAY_L"),
            ("LL Reset Limit", "RL_LL", "DELAY_LL"),
        ]
        blk_name = "SRS / INTERL" if loop.is_srs else "INTERL"
        for lbl, vpin, dpin in interls:
            if vpin in pins:
                key = (lbl, pins[vpin], blk_name)
                if key not in seen_limits:
                    seen_limits.add(key)
                    limits.append(
                        AlarmLimitRow(
                            limit=lbl,
                            value=pins[vpin],
                            hysteresis=il_hyst,
                            alarm="Interlock / Trip" if "Reset" not in lbl else "Reset Threshold",
                            delay=pins.get(dpin, "0 s"),
                            block=blk_name,
                        )
                    )

        if "DEVH" in pins or "ALARM DH" in sh.hmi_alarms:
            key = ("Deviation High", pins.get("DEVH", "> 2%"))
            if key not in seen_limits:
                seen_limits.add(key)
                limits.append(
                    AlarmLimitRow(
                        limit="Deviation High",
                        value=pins.get("DEVH", "Per FCD config"),
                        hysteresis=pins.get("DHYS", "Default"),
                        alarm="Yes (DAH)" if "ALARM DH" in sh.hmi_alarms else "Per HMI",
                        delay=pins.get("DELAY_H", "5 s / 60 s"),
                        block="PID" if "PID" in fb_list else "MANL",
                    )
                )
        if "DEVL" in pins or "ALARM DL" in sh.hmi_alarms:
            key = ("Deviation Low", pins.get("DEVL", "> 2%"))
            if key not in seen_limits:
                seen_limits.add(key)
                limits.append(
                    AlarmLimitRow(
                        limit="Deviation Low",
                        value=pins.get("DEVL", "Per FCD config"),
                        hysteresis=pins.get("DHYS", "Default"),
                        alarm="Yes (DAL)" if "ALARM DL" in sh.hmi_alarms else "Per HMI",
                        delay=pins.get("DELAY_L", "5 s / 60 s"),
                        block="PID" if "PID" in fb_list else "MANL",
                    )
                )

        if "ALARM SE" in sh.hmi_alarms or "AIND" in fb_list or "LIZLY" in fb_list:
            key = ("Sensor Fault (SEA)", "4–20 mA Out of Range / Fault")
            if key not in seen_limits:
                seen_limits.add(key)
                limits.append(
                    AlarmLimitRow(
                        limit="Sensor Fault (SEA)",
                        value="Open / Short / Fault",
                        hysteresis="N/A",
                        alarm="Yes (SEA)",
                        delay="Instantaneous / IO scan",
                        block="AIND / IO",
                    )
                )

    if not limits and loop.archetype in (
        LoopArchetype.CALCULATION,
        LoopArchetype.TRANSMITTER,
        LoopArchetype.CONTROL_LOOP,
        LoopArchetype.HAND_CONTROL,
    ):
        hmi_al = ", ".join(sorted({a for sh in loop.raw_sheets for a in sh.hmi_alarms}))
        limits.append(
            AlarmLimitRow(
                limit="HMI / IO Configured Alarms",
                value=hmi_al or "No Process Limits Configured",
                hysteresis="Standard",
                alarm="Yes" if hmi_al else "No",
                delay="0 s" if hmi_al else "N/A",
                block=", ".join(loop.raw_sheets[0].function_blocks[:2]) if loop.raw_sheets else (loop.function_code or "DCS"),
            )
        )

    if loop.archetype in (LoopArchetype.SWITCH, LoopArchetype.STATUS, LoopArchetype.SEQUENCE_GROUP):
        has_alarm = any(
            sh.hmi_alarms or any("ALARM" in " ".join(o.raw_lines).upper() for o in sh.outputs)
            for sh in loop.raw_sheets
        )
        if loop.archetype == LoopArchetype.SWITCH:
            states.append(
                StateAlarmRow(
                    state="0 = Alarm / Fault / Tripped (Fail-Safe NC)",
                    alarm="Yes" if has_alarm else "Per HMI Indication",
                    delay=next((sh.pin_values.get("DELAY", "0 s") for sh in loop.raw_sheets if "DELAY" in sh.pin_values), "0 s"),
                    block=loop.function_code or "DI Switch",
                )
            )
            states.append(StateAlarmRow(state="1 = Normal / Healthy", alarm="No", delay="N/A", block="DI Switch"))
        else:
            blk = (", ".join(loop.raw_sheets[0].function_blocks[:2]) if loop.raw_sheets and loop.raw_sheets[0].function_blocks else "Logic")
            states.append(
                StateAlarmRow(
                    state="1 = Active / Permissive Met / Trip Active (per logic)",
                    alarm="Yes (Trip / Status)" if (loop.is_srs or has_alarm) else "HMI Status",
                    delay=next((sh.pin_values.get("DELAY", "0 s") for sh in loop.raw_sheets if "DELAY" in sh.pin_values), "0 s"),
                    block=blk,
                )
            )
            states.append(StateAlarmRow(state="0 = Inactive / Normal / Reset", alarm="No", delay="N/A", block="Logic"))

    if loop.archetype == LoopArchetype.ON_OFF_VALVE:
        is_motval = any("MOTVAL" in sh.function_blocks for sh in loop.raw_sheets)
        v_delays.append(("Position Error Open (Open limit not reached after Open command)", "15 s (per VALVE/MOTVAL block)"))
        v_delays.append(("Position Error Closed (Closed limit not reached after Close command)", "15 s / 20 s (per VALVE/MOTVAL block)"))
        if is_motval:
            v_delays.append(("Motor Thermal / Torque Overload Fault", "Instantaneous trip"))

    return limits, states, v_delays


def _resolve_valve_fail_mode(loop: ConsolidatedLoop, valve_hints: Dict[str, str], pid_list: List[str]) -> str:
    all_fbs = {fb for sh in loop.raw_sheets for fb in sh.function_blocks}
    hint = valve_hints.get(loop.unit_tag, "")
    pid_str = f" (P&ID {', '.join(pid_list)})" if pid_list else ""

    if "MOTVAL" in all_fbs:
        return f"Electric Motorised Actuator — Fail Last / Stay-Put on loss of power{pid_str}."
    if loop.archetype == LoopArchetype.CONTROL_LOOP:
        out_txt = " ".join(o.format_text().upper() for sh in loop.raw_sheets for o in sh.outputs)
        if "VSD" in out_txt or "FAN" in out_txt or "PUMP" in out_txt or "FEEDER" in out_txt:
            return f"N/A — Output modulates Variable Speed Drive (VSD) / cascade setpoint rather than a direct pneumatic valve{pid_str}."
        if hint:
            return f"{hint}{pid_str}."
        return f"Pneumatic / Modulating Control Valve — Fail position (FC/FO) per P&ID fail arrow{pid_str}; controller supports forced safe output via FC1/FC2."
    if loop.archetype == LoopArchetype.HAND_CONTROL:
        out_txt = " ".join(o.format_text().upper() for sh in loop.raw_sheets for o in sh.outputs)
        if "VSD" in out_txt or "SPEED" in loop.description.upper():
            return f"N/A — Speed station to VSD{pid_str}."
        if hint:
            return f"{hint}{pid_str}."
        return f"Fail position (FC / FO / Damper stay) per P&ID fail convention{pid_str} upon instrument air or signal failure."
    if loop.archetype == LoopArchetype.ON_OFF_VALVE:
        if hint:
            return f"{hint}{pid_str}."
        desc_up = loop.description.upper()
        if any(k in desc_up for k in ("VENT", "BYPASS", "PRESSURE RELIEF", "COOLING", "SEAL AIR")):
            return f"Pneumatic Solenoid On-Off Valve — Energise/De-energise action per P&ID fail symbol{pid_str}."
        return f"Fail Closed (Energise to Open via solenoid DO) per standard process safety convention; verify exact fail arrow on P&ID{pid_str}."
    return "N/A"


def cross_reference_and_enrich(
    fcd_results: Dict[str, dict],
    pid_sheets: List[PIDSheet],
    pid_tag_index: Dict[str, List[PIDSheet]],
    pid_valve_hints: Dict[str, str],
    manual_data: ManualData,
    config: ProjectConfig,
) -> Dict[str, List[ConsolidatedLoop]]:
    """Cross-reference all FCD loops against P&IDs & OEM Manual and populate FDS table rows."""
    loop_desc_lookup: Dict[str, str] = {}
    for fdata in fcd_results.values():
        for lp in fdata["loops"]:
            loop_desc_lookup[lp.unit_tag] = lp.description

    legend_set = set(config.tag_patterns.legend_doc_nos)
    all_loops_by_fcd: Dict[str, List[ConsolidatedLoop]] = {}

    for fcd_id, fdata in sorted(fcd_results.items()):
        enriched_list: List[ConsolidatedLoop] = []
        sub_cfg = config.subsystems.get(fcd_id)
        sub_name = sub_cfg.title if sub_cfg else fcd_id

        for lp in fdata["loops"]:
            cand_tags = [lp.unit_tag] + [t for sh in lp.raw_sheets for t in sh.all_tags]
            # Add 1-hop linked rail tags so CLC/BMS loops inherit physical P&IDs of connected devices
            for sh in lp.raw_sheets:
                for sig in sh.inputs + sh.outputs:
                    if sig.ref_tag and sig.ref_tag not in cand_tags:
                        cand_tags.append(sig.ref_tag)
            pid_doc_set = []
            seen_pids = set()
            for tg in cand_tags:
                for psh in pid_tag_index.get(tg, []):
                    if psh.doc_no not in legend_set and psh.doc_no not in seen_pids:
                        seen_pids.add(psh.doc_no)
                        pid_doc_set.append(psh.doc_no)
            lp.pid_refs = sorted(pid_doc_set)[:8]

            manual_txt = manual_data.control_loop_narratives.get(lp.unit_tag, "")
            if not manual_txt:
                desc_words = [
                    w for w in re.findall(r"[A-Z0-9]{4,}", lp.description.upper())
                    if w not in ("CONTROL", "SYSTEM", "PLANT")
                ]
                for head, body in manual_data.control_loop_narratives.items():
                    if desc_words and sum(1 for w in desc_words if w in head.upper()) >= 2:
                        manual_txt = f"[OEM Manual {head}] {body[:700]}"
                        break
            lp.manual_narrative = manual_txt

            inputs_fmt: List[str] = []
            outputs_fmt: List[str] = []
            ranges_all: List[str] = []
            fbs_all: List[str] = []
            pins_merged: Dict[str, str] = {}
            fung_all: List[str] = []
            calc_all: List[str] = []
            steps_all: List[str] = []

            for sh in lp.raw_sheets:
                for sig in sh.inputs:
                    txt = _format_xref(sig, loop_desc_lookup, config.draw_no_to_fcd)
                    if txt and txt not in inputs_fmt:
                        inputs_fmt.append(txt)
                for sig in sh.outputs:
                    txt = _format_xref(sig, loop_desc_lookup, config.draw_no_to_fcd)
                    if txt and txt not in outputs_fmt:
                        outputs_fmt.append(txt)
                for r in sh.hmi_ranges:
                    if r not in ranges_all:
                        ranges_all.append(r)
                for fb in sh.function_blocks:
                    if fb not in fbs_all:
                        fbs_all.append(fb)
                for pk, pv in sh.pin_values.items():
                    pins_merged.setdefault(pk, pv)
                for curve in sh.fung_curves:
                    cstr = ", ".join(f"({x} -> {y})" for x, y in curve[:10])
                    if cstr and cstr not in fung_all:
                        fung_all.append(cstr)
                for c in sh.calc_notes:
                    if c not in calc_all:
                        calc_all.append(c)
                for st in sh.step_labels:
                    if st not in steps_all:
                        steps_all.append(st)

            limits_rows, state_rows, valve_delays = _extract_limits_and_alarms(lp)
            lp.limits_alarms = limits_rows
            lp.state_alarms = state_rows
            lp.valve_delays = valve_delays

            srs_badge = " [SRS / Safety-Related Protection System]" if lp.is_srs else ""
            sheet_ref = _fmt_sheet_list(lp.sheet_numbers, lp.total_fcd_pages or 1)
            pid_note = ", ".join(lp.pid_refs) if lp.pid_refs else "Refer to Area P&IDs in References"

            desc_body = f"{lp.description} ({lp.variable_type or lp.archetype.value}, Function: {lp.function_code or 'DCS'}){srs_badge} in the {sub_name}."
            if lp.manual_narrative:
                desc_body += f"\n\n{lp.manual_narrative}"

            rel_lines = [o for o in outputs_fmt if "Ref:" in o or "Draw." in o] or outputs_fmt[:]
            related_str = "\n".join(f"• {x}" for x in rel_lines) if rel_lines else "HMI indication & plant historian logging only."

            notes_parts = [
                f"FCD Source: {fcd_id} (Draw. no: {lp.draw_no}), {sheet_ref}.",
                f"P&ID Reference(s): {pid_note}.",
                f"Function Blocks: {', '.join(fbs_all) if fbs_all else lp.function_code or 'Standard FUP'}.",
            ]
            if lp.is_srs:
                notes_parts.append("Safety Integrity Note: Implemented in Safety Related System (SIS / SRS); overrides DCS BPCS commands unconditionally.")
            notes_str = "\n".join(notes_parts)

            inputs_str = "\n".join(f"• {x}" for x in inputs_fmt) if inputs_fmt else "Internal logic / HMI operator input per FCD sheet."
            outputs_str = "\n".join(f"• {x}" for x in outputs_fmt) if outputs_fmt else "HMI display & internal status."

            interlock_inputs = [
                x for x in inputs_fmt
                if any(k in x.upper() for k in ("INT", "TRIP", "BMS", "SRS", "SIS", "LOLO", "HIHI", "FAULT", "ES-", "EE-", "IL_", "FC1", "FC2", "EMERGENCY", "STOP", "LIMIT"))
            ]
            normal_inputs = [x for x in inputs_fmt if x not in interlock_inputs]

            range_str = "; ".join(ranges_all) if ranges_all else "Per Field Instrument / Calibration Sheet (0–100%)"
            vfail_str = _resolve_valve_fail_mode(lp, pid_valve_hints, lp.pid_refs)

            rows: Dict[str, str] = {"Description": desc_body, "Related Controls": related_str, "Notes": notes_str}

            if lp.archetype == LoopArchetype.CALCULATION:
                calc_details = []
                if calc_all:
                    calc_details.append(f"Formula / Logic: {'; '.join(calc_all)}")
                if fung_all:
                    calc_details.append(f"FUNG Characterisation Curve: {fung_all[0]}")
                for blk in ("AVG2", "AVG3", "AVG5", "SQRT", "PT1", "LIMIT", "RAMP", "SEL"):
                    if blk in fbs_all:
                        calc_details.append(f"Uses {blk} computation block")
                if "DEV" in pins_merged:
                    calc_details.append(f"Deviation Tolerance: {pins_merged['DEV']}")
                extra = ("\n" + "\n".join(calc_details)) if calc_details else ""
                rows["Inputs"] = f"{inputs_str}{extra}"
                rows["Ranges"] = f"Display Range: {range_str}"
                rows["Limits & Alarms"] = "See configured limits and alarms below:"

            elif lp.archetype == LoopArchetype.TRANSMITTER:
                filt = pins_merged.get("FILTER") or pins_merged.get("FIL")
                filt_note = f"\nInput Filter Time (FILTER): {filt}" if filt else ""
                rows["Inputs"] = f"{inputs_str}{filt_note}"
                rows["Ranges"] = f"Transmitter / Display Range: {range_str}\nSensor Fault (SEA): Raised on open-loop or out-of-range (<3.6 mA / >21 mA)."
                rows["Limits & Alarms"] = "See configured alarm and interlock limits below:"

            elif lp.archetype == LoopArchetype.SWITCH:
                rows["Inputs"] = inputs_str
                rows["States"] = "1 = Normal / Healthy (fail-safe closed contact)\n0 = Tripped / Active / Fault (fail-safe open contact)"
                rows["States & Alarms"] = "Fail-safe digital switch state mapping:"

            elif lp.archetype == LoopArchetype.STATUS:
                logic_ops = ", ".join(sorted({op for sh in lp.raw_sheets for op in sh.logic_notes}))
                rows["Inputs"] = inputs_str + (f"\nLogic Gates Used: {logic_ops}" if logic_ops else "")
                rows["States"] = "1 = Condition Active / Permissive Satisfied / Trip Activated\n0 = Condition Inactive / Normal / Trip Reset"
                rows["Alarms"] = "Status / Trip State Matrix:"

            elif lp.archetype == LoopArchetype.CONTROL_LOOP:
                condir = pins_merged.get("CONDIR", "")
                if condir == "0":
                    action = "Direct Acting (CONDIR = 0: controller output increases when measurement PV increases)"
                elif condir == "1":
                    action = "Reverse Acting (CONDIR = 1: controller output decreases when measurement PV increases)"
                else:
                    action = "Per PID block CONDIR setting on FCD (Direct = 0 / Reverse = 1)"

                sp_rng = f"{pins_merged.get('SPL', 'SPL')} ... {pins_merged.get('SPH', 'SPH')}" if ("SPL" in pins_merged or "SPH" in pins_merged) else range_str
                out_rng = f"{pins_merged.get('OUTL', '0%')} ... {pins_merged.get('OUTH', '100%')}"
                rows["Inputs"] = inputs_str
                rows["Ranges"] = f"Measured Variable Range: {range_str}\nSet Point Range: {sp_rng}\nOutput Range: {out_rng}"
                rows["Control"] = (
                    f"Control Action: {action}\n"
                    f"Manual Mode: Per loop configuration (disabled on cascade/master loops; internal SP tracks PV for bumpless transfer).\n"
                    f"Auto Mode: Operator adjusts Auto Setpoint (ASP) within [{sp_rng}].\n"
                    f"Remote Mode: Controller tracks Remote Setpoint (RSP) via SP ramp with bumpless switchover."
                )
                fc_lines = []
                if "FC_IN1" in pins_merged:
                    fc_lines.append(f"Force 1 (FC1) -> Forces output to {pins_merged['FC_IN1']}")
                if "FC_IN2" in pins_merged:
                    fc_lines.append(f"Force 2 (FC2, highest priority) -> Forces output to {pins_merged['FC_IN2']}")
                if interlock_inputs:
                    fc_lines.extend(f"• {x}" for x in interlock_inputs)
                rows["Interlocks"] = "\n".join(fc_lines) if fc_lines else "Safety/Process force conditions (FC1 / FC2) and tracking interlocks per FCD sheet."

                param_parts = ["Algorithm: Standard PID Function Block."]
                for k, lbl in [("SP RAMP", "Setpoint Ramp"), ("Y RAMP", "Output Ramp"), ("Kp", "Proportional Gain"), ("Ti", "Integral Time"), ("Td", "Derivative Time")]:
                    if k in pins_merged:
                        param_parts.append(f"{lbl}: {pins_merged[k]}")
                if fung_all:
                    param_parts.append(f"Gain / Feedforward Characterisation (FUNG): {fung_all[0]}")
                rows["Control Parameters"] = "\n".join(param_parts)
                rows["Limits & Alarms"] = "See configured PID alarm and deviation limits below:"
                rows["Valve Fail Mode"] = vfail_str
                rows["Outputs"] = outputs_str

            elif lp.archetype == LoopArchetype.HAND_CONTROL:
                rows["Inputs"] = inputs_str
                rows["Ranges"] = f"Measured Variable / Position Feedback Range: {range_str}\nOutput Range: {pins_merged.get('SPL', '0%')} ... {pins_merged.get('SPH', '100%')}"
                rows["Control"] = (
                    f"Manual Mode: Operator directly adjusts output via faceplate within [{pins_merged.get('SPL', '0%')} ... {pins_merged.get('SPH', '100%')}].\n"
                    f"Remote Mode: Output tracks Remote Setpoint (RSP) from governing closed-loop controller ({pins_merged.get('Y RAMP', 'rate-limited ramp')})."
                    + (f"\nCharacterisation Curve (FUNG): {fung_all[0]}" if fung_all else "")
                )
                fc_lines = []
                if "FC_IN1" in pins_merged:
                    fc_lines.append(f"FC1 -> Forces station output to {pins_merged['FC_IN1']}")
                if "FC_IN2" in pins_merged:
                    fc_lines.append(f"FC2 (priority) -> Forces station output to {pins_merged['FC_IN2']}")
                if interlock_inputs:
                    fc_lines.extend(f"• {x}" for x in interlock_inputs)
                rows["Interlocks"] = "\n".join(fc_lines) if fc_lines else "Forced safe position (FC1/FC2) active under trip or startup interlock conditions."
                rows["Limits & Alarms"] = "Position feedback discrepancy and configured limits:"
                rows["Valve Fail Mode"] = vfail_str
                rows["Outputs"] = outputs_str

            elif lp.archetype == LoopArchetype.ON_OFF_VALVE:
                is_motval = "MOTVAL" in fbs_all
                rows["Inputs"] = inputs_str
                rows["Control"] = (
                    f"Actuator Type: {'Electric Motorised Valve (MOTVAL)' if is_motval else 'Pneumatic / Solenoid On-Off Valve (VALVE)'}.\n"
                    f"Manual Mode: Operator selects Open / Close from HMI faceplate (subject to safety & process permissives).\n"
                    f"Remote / Auto Mode: Valve commanded automatically by Subgroup Control (SGC), Sequence (SQ), or Interlock logic."
                )
                rows["Interlocks"] = "\n".join(f"• {x}" for x in interlock_inputs) if interlock_inputs else "Safety Interlocks (SIS/SRS) & Process Interlocks lock/close valve per FCD inputs."
                rows["Limits & Alarms"] = "Valve travel supervision and fault alarms:"
                rows["Valve Fail Mode"] = vfail_str
                rows["Outputs"] = outputs_str

            elif lp.archetype in (LoopArchetype.DOL_MOTOR, LoopArchetype.VSD_MOTOR):
                is_vsd = lp.archetype == LoopArchetype.VSD_MOTOR
                is_2dir = "MOT2DIR" in fbs_all
                rows["Inputs"] = ("\n".join(f"• {x}" for x in normal_inputs) if normal_inputs else inputs_str)
                if is_vsd:
                    rows["Ranges"] = (
                        "Full Load Current: 0 ... 150% (via VSD Bus if fitted)\n"
                        f"Speed Actual / Setpoint Range: {range_str}"
                    )
                    rows["Control"] = (
                        "Manual Mode: Operator starts/stops drive and sets manual speed SP on HMI faceplate.\n"
                        "Remote / Auto Mode: Start/Stop controlled by SGC/SQ sequence; Speed Reference tracks governing CLC controller RSP (with FUNG fan/pump curve if fitted)."
                    )
                else:
                    rows["Ranges"] = f"Full Load Current: {range_str if ('%' in range_str or 'A' in range_str) else 'Per MCC Motor Data Sheet (0...150% if monitored)'}"
                    rows["Control"] = (
                        f"Drive Type: {'Two-Direction Reversing DOL Motor (MOT2DIR — must stop completely before reversing)' if is_2dir else 'Single-Direction DOL Motor (MOT1DIR)'}.\n"
                        f"Manual Mode: Operator starts/stops motor from HMI faceplate.\n"
                        f"Remote / Auto Mode: Automatic start/stop controlled by SGC / SQ / Duty-Standby Switchover (AS)."
                    )
                rows["Interlocks"] = (
                    "\n".join(f"• {x}" for x in interlock_inputs)
                    if interlock_inputs
                    else "Safety Interlocks (IL_ABS / Emergency Stop / SRS Trips) and Process Interlocks (RELEASE / IL_LIM) per FCD."
                )
                rows["Alarms"] = (
                    "• Run Feedback Error (F_RUN mismatch > 15 s)\n"
                    "• MCC / VSD Thermal & Drive Fault\n"
                    "• High Current / Torque / Speed Deviation Alarms (where AIND/MANL fitted)"
                )
                rows["Outputs"] = outputs_str

            elif lp.archetype == LoopArchetype.SEQUENCE_GROUP:
                rows["Inputs"] = inputs_str
                rows["States"] = "IDLE / STOPPED -> STARTING -> RUNNING / ACTIVE -> STOPPING / FAULT HOLD"
                rows["Control"] = (
                    f"Block Type: {', '.join(fb for fb in fbs_all if fb in ('SGC', 'GC', 'AS', 'STEP')) or lp.function_code}.\n"
                    f"Operator Commands: Manual ON/OFF, Step Advance / Hold, Auto Switchover (for AS duty/standby).\n"
                    f"Sequences advance step-by-step once step transition permissives are met within configured supervision timers."
                )
                if steps_all:
                    rows["Control"] += f"\nDetected Sequence Steps ({len(steps_all)}): {', '.join(steps_all[:25])}"
                rows["Interlocks"] = "\n".join(f"• {x}" for x in interlock_inputs) if interlock_inputs else "Sequence Hold / Abort triggered on loss of critical permissives or safety trip."
                rows["Alarms"] = "Sequence Step Supervision Timeout / Permissive Not Met / Group Fault Alarm."
                rows["Outputs"] = outputs_str

            lp.rows = rows
            enriched_list.append(lp)

        all_loops_by_fcd[fcd_id] = enriched_list

    return all_loops_by_fcd
