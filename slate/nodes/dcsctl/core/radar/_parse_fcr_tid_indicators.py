def _parse_fcr_tid_indicators(kv: dict[str, str], tid_tgts: int, out: dict[str, Any]) -> None:
    mm = kv.get("HUD_Window8_MasterMode", "").upper()
    if any(t in mm for t in ("MRM", "DGFT", "MSL", "A-A", "A/A")) or mm == "AA":
        out["master_mode"] = "A/A"
    elif "NAV" in mm:
        out["master_mode"] = "NAV"
    elif any(t in mm for t in ("A/G", "CCIP", "CCRP", "DTOS")) or mm == "AG":
        out["master_mode"] = "A/G"
    if "FRIEND" in kv.get("HUD_AA_TD_box_FRIEND_cue", "").upper() or kv.get("RADAR_STT_FRIENDLY", "").startswith("1"):
        out["locked_friendly"] = True
    if kv.get("HUD_AA_DLZ_TgtClosureRate", "").strip():
        out["locked"] = True
    flood = kv.get("HUD_AA_targetRange_FLOOD", "").upper().replace("RNG", "").strip()
    slant = kv.get("HUD_Window10_SlantRange", "").upper().strip()
    has_closure = bool(kv.get("HUD_AA_DLZ_TgtClosureRate", "").strip())
    for is_slant, raw in ((False, flood), (True, slant)):
        if not raw or (is_slant and not (raw.startswith("F") or (has_closure and "X" not in raw))):
            continue
        try:
            fv = float((raw[1:] if raw.startswith("F") else raw).split()[0])
        except ValueError:
            continue
        if 0.05 < fv < 99.0 and "locked_range_nm" not in out:
            out["locked_range_nm"], out["locked"] = round(fv, 1), True
    rm2 = kv.get("RADAR_MODE", "").upper().strip()
    if rm2:
        rm_key = rm2.split(".", 1)[0] if rm2[0].isdigit() else rm2
        rm_hit = {"0": ("off", ""), "1": ("opr", "RWS"), "2": ("opr", "ACQ"), "3": ("opr", "STT"), "RWS": ("opr", "RWS"), "TWS": ("opr", "TWS"), "ACQ": ("opr", "ACQ"), "STT": ("opr", "STT")}.get(rm_key)
        if rm_hit is not None:
            out["power"] = rm_hit[0] if rm_hit[0] == "opr" else out.get("power", "off")
            if rm_hit[1]:
                out.setdefault("mode", rm_hit[1])
                out["radar_page_visible"] = True
                if rm_hit[1] == "STT":
                    out["locked"] = True
    if "mode" not in out:
        for k, v in kv.items():
            vu, kl = v.upper(), k.lower()
            if vu in ("TWS", "RWS", "ACM", "SAM", "STT", "VSR", "NO RAD") and ("fcr" in kl or "rdr" in kl or "radar" in kl or " table." in kl):
                out["mode"], out["radar_page_visible"] = ("NO_RAD" if vu == "NO RAD" else vu), True
                if vu in ("STT", "SAM"):
                    out["locked"] = True
                if vu != "NO RAD":
                    out.setdefault("power", "opr")
                break
    for lo_k, hi_k in (("Min_Search_Altitude", "Max_Search_Altitude"), ("TID_RADEXT_LOWER", "TID_RADEXT_UPPER")):
        lo, hi = kv.get(lo_k, ""), kv.get(hi_k, "")
        if lo.isdigit() and hi.isdigit():
            out["elev_band_ft"] = (int(lo) * 1000, int(hi) * 1000)
            break
    if tid_tgts > 0 or "TID_RADEXT_UPPER" in kv:
        out.setdefault("power", "opr")
    if tid_tgts > 0:
        out["track_count"] = tid_tgts
