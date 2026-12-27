// SPDX-License-Identifier: GPL-3.0-or-later
// Optional, strictly read-only, single-player-only BepInEx 5 telemetry exporter
// for Nuclear Option -> Joker 2 (dcsctl).
//
// Safety invariants:
// - Never patches or modifies NuclearOption.exe, Assembly-CSharp.dll, or game state.
// - Never uses Harmony or invokes mutating cockpit/weapon/countermeasure methods.
// - Automatically disables itself whenever multiplayer is detected and only exports
//   telemetry while GameManager.gameState == GameState.SinglePlayer.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using BepInEx;
using UnityEngine;

namespace JokerTelemetry
{
    [BepInPlugin(PluginGuid, PluginName, PluginVersion)]
    public sealed class JokerTelemetryPlugin : BaseUnityPlugin
    {
        public const string PluginGuid = "com.dcsctl.joker.nuclearoption.telemetry";
        public const string PluginName = "Joker Nuclear Option Read-Only Telemetry";
        public const string PluginVersion = "0.1.0";

        private const float SampleIntervalSeconds = 0.2f; // 5 Hz
        private const float MpsToKnots = 1.943844f;
        private const float MetersToFeet = 3.28084f;
        private const BindingFlags AnyMember =
            BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static;

        private string _telemetryPath = string.Empty;
        private float _nextSampleUnscaledTime;
        private bool _reflectionReady;
        private bool _multiplayerDisabled;

        // Cached reflection handles into Assembly-CSharp (strictly read-only access).
        private PropertyInfo _gmGameStateProp;
        private MethodInfo _gmGetLocalAircraftMethod;
        private PropertyInfo _mmCurrentMissionProp;

        private PropertyInfo _acDefinitionProp;
        private FieldInfo _acAirborneField;
        private FieldInfo _acGearDeployedField;
        private FieldInfo _acMissileWarningField;
        private FieldInfo _acKnownRadarSourcesField;
        private FieldInfo _acCountermeasureManagerField;
        private FieldInfo _unitSpeedField;
        private FieldInfo _unitRadarAltField;
        private FieldInfo _unitWeaponStationsField;
        private FieldInfo _unitNameField;

        private FieldInfo _defUnitNameField;
        private FieldInfo _defCodeField;

        private FieldInfo _mwKnownMissilesField;
        private FieldInfo _missileSeekerField;
        private MethodInfo _seekerGetTypeMethod;

        private MethodInfo _cmGetActiveMethod;
        private FieldInfo _cmStationsField;
        private FieldInfo _cmDisplayNameField;
        private FieldInfo _cmAmmoField;

        private FieldInfo _wsAmmoField;
        private FieldInfo _wsWeaponInfoField;
        private FieldInfo _wiGunField;
        private FieldInfo _wiMissileField;
        private FieldInfo _wiShortNameField;
        private FieldInfo _wiWeaponNameField;

        private void Awake()
        {
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (string.IsNullOrEmpty(localAppData))
            {
                localAppData = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                    "AppData",
                    "Local");
            }

            string dir = Path.Combine(localAppData, "dcsctl", "nuclear_option");
            Directory.CreateDirectory(dir);
            _telemetryPath = Path.Combine(dir, "telemetry.json");
            Logger.LogInfo("Joker read-only telemetry initialized (single-player only, 5 Hz): " + _telemetryPath);
        }

        private void OnDestroy()
        {
            RemoveTelemetryFileQuietly();
        }

        private void Update()
        {
            if (_multiplayerDisabled)
            {
                return;
            }

            float now = Time.unscaledTime;
            if (now < _nextSampleUnscaledTime)
            {
                return;
            }
            _nextSampleUnscaledTime = now + SampleIntervalSeconds;

            if (!_reflectionReady && !TryBindGameTypes())
            {
                return;
            }

            string gameState = ReadGameStateName();
            if (string.Equals(gameState, "Multiplayer", StringComparison.OrdinalIgnoreCase))
            {
                _multiplayerDisabled = true;
                RemoveTelemetryFileQuietly();
                Logger.LogWarning("Multiplayer detected; JokerTelemetryPlugin disabled for this session.");
                enabled = false;
                return;
            }

            if (!string.Equals(gameState, "SinglePlayer", StringComparison.OrdinalIgnoreCase))
            {
                RemoveTelemetryFileQuietly();
                return;
            }

            object aircraft = TryGetLocalAircraft();
            if (aircraft == null)
            {
                RemoveTelemetryFileQuietly();
                return;
            }

            try
            {
                string json = BuildTelemetryJson(aircraft);
                WriteAtomicJson(_telemetryPath, json);
            }
            catch (Exception ex)
            {
                Logger.LogDebug("Joker telemetry snapshot skipped: " + ex.Message);
            }
        }

        private bool TryBindGameTypes()
        {
            Assembly gameAsm = FindAssembly("Assembly-CSharp");
            if (gameAsm == null)
            {
                return false;
            }

            Type gmType = gameAsm.GetType("GameManager");
            Type acType = gameAsm.GetType("Aircraft");
            Type unitType = gameAsm.GetType("Unit");
            if (gmType == null || acType == null || unitType == null)
            {
                return false;
            }

            _gmGameStateProp = gmType.GetProperty("gameState", AnyMember);
            _gmGetLocalAircraftMethod = gmType.GetMethod(
                "GetLocalAircraft",
                BindingFlags.Public | BindingFlags.Static,
                null,
                new[] { acType.MakeByRefType() },
                null);

            Type mmType = gameAsm.GetType("MissionManager");
            _mmCurrentMissionProp = mmType != null ? mmType.GetProperty("CurrentMission", AnyMember) : null;

            _acDefinitionProp = acType.GetProperty("definition", AnyMember);
            _acAirborneField = acType.GetField("airborne", AnyMember);
            _acGearDeployedField = acType.GetField("gearDeployed", AnyMember);
            _acMissileWarningField = acType.GetField("missileWarning", AnyMember);
            _acKnownRadarSourcesField = acType.GetField("knownRadarSources", AnyMember);
            _acCountermeasureManagerField = acType.GetField("countermeasureManager", AnyMember);

            _unitSpeedField = unitType.GetField("speed", AnyMember);
            _unitRadarAltField = unitType.GetField("radarAlt", AnyMember);
            _unitWeaponStationsField = unitType.GetField("weaponStations", AnyMember);
            _unitNameField = unitType.GetField("unitName", AnyMember);

            Type unitDefType = gameAsm.GetType("UnitDefinition");
            if (unitDefType != null)
            {
                _defUnitNameField = unitDefType.GetField("unitName", AnyMember);
                _defCodeField = unitDefType.GetField("code", AnyMember);
            }

            Type mwType = gameAsm.GetType("MissileWarning");
            if (mwType != null)
            {
                _mwKnownMissilesField = mwType.GetField("knownMissiles", AnyMember);
            }

            Type missileType = gameAsm.GetType("Missile");
            if (missileType != null)
            {
                _missileSeekerField = missileType.GetField("seeker", AnyMember);
            }

            Type seekerType = gameAsm.GetType("MissileSeeker");
            if (seekerType != null)
            {
                _seekerGetTypeMethod = seekerType.GetMethod("GetSeekerType", AnyMember);
            }

            Type cmMgrType = gameAsm.GetType("CountermeasureManager");
            if (cmMgrType != null)
            {
                _cmGetActiveMethod = cmMgrType.GetMethod("GetActiveCountermeasure", AnyMember);
                _cmStationsField = cmMgrType.GetField("countermeasureStations", AnyMember);
            }

            Type cmType = gameAsm.GetType("Countermeasure");
            if (cmType != null)
            {
                _cmDisplayNameField = cmType.GetField("displayName", AnyMember);
                _cmAmmoField = cmType.GetField("ammo", AnyMember);
            }

            Type wsType = gameAsm.GetType("WeaponStation");
            if (wsType != null)
            {
                _wsAmmoField = wsType.GetField("Ammo", AnyMember);
                _wsWeaponInfoField = wsType.GetField("WeaponInfo", AnyMember);
            }

            Type wiType = gameAsm.GetType("WeaponInfo");
            if (wiType != null)
            {
                _wiGunField = wiType.GetField("gun", AnyMember);
                _wiMissileField = wiType.GetField("missile", AnyMember);
                _wiShortNameField = wiType.GetField("shortName", AnyMember);
                _wiWeaponNameField = wiType.GetField("weaponName", AnyMember);
            }

            _reflectionReady = _gmGameStateProp != null && _gmGetLocalAircraftMethod != null;
            return _reflectionReady;
        }

        private static Assembly FindAssembly(string simpleName)
        {
            Assembly[] loaded = AppDomain.CurrentDomain.GetAssemblies();
            for (int i = 0; i < loaded.Length; i++)
            {
                if (string.Equals(loaded[i].GetName().Name, simpleName, StringComparison.Ordinal))
                {
                    return loaded[i];
                }
            }
            return null;
        }

        private string ReadGameStateName()
        {
            if (_gmGameStateProp == null)
            {
                return string.Empty;
            }
            object val = _gmGameStateProp.GetValue(null, null);
            return val != null ? val.ToString() : string.Empty;
        }

        private object TryGetLocalAircraft()
        {
            if (_gmGetLocalAircraftMethod == null)
            {
                return null;
            }
            object[] args = new object[] { null };
            object okObj = _gmGetLocalAircraftMethod.Invoke(null, args);
            bool ok = okObj is bool && (bool)okObj;
            if (!ok || ReferenceEquals(args[0], null))
            {
                return null;
            }
            if (args[0] is UnityEngine.Object uo && uo == null)
            {
                return null;
            }
            return args[0];
        }

        private string ReadSessionName()
        {
            try
            {
                if (_mmCurrentMissionProp != null)
                {
                    object mission = _mmCurrentMissionProp.GetValue(null, null);
                    if (mission != null)
                    {
                        PropertyInfo nameProp = mission.GetType().GetProperty("Name", AnyMember);
                        FieldInfo nameField = mission.GetType().GetField("Name", AnyMember);
                        object raw = nameProp != null
                            ? nameProp.GetValue(mission, null)
                            : (nameField != null ? nameField.GetValue(mission) : null);
                        string title = raw as string;
                        if (!string.IsNullOrWhiteSpace(title))
                        {
                            return title.Trim();
                        }
                    }
                }
            }
            catch
            {
                // Fall back cleanly if mission metadata is unavailable.
            }
            return "singleplayer";
        }

        private string ReadAircraftName(object aircraft)
        {
            object def = _acDefinitionProp != null ? _acDefinitionProp.GetValue(aircraft, null) : null;
            if (def != null)
            {
                string unitName = _defUnitNameField != null ? _defUnitNameField.GetValue(def) as string : null;
                if (!string.IsNullOrWhiteSpace(unitName))
                {
                    return unitName.Trim();
                }
                string code = _defCodeField != null ? _defCodeField.GetValue(def) as string : null;
                if (!string.IsNullOrWhiteSpace(code))
                {
                    return code.Trim();
                }
            }
            string fallback = _unitNameField != null ? _unitNameField.GetValue(aircraft) as string : null;
            return !string.IsNullOrWhiteSpace(fallback) ? fallback.Trim() : "Unknown";
        }

        private string BuildTelemetryJson(object aircraft)
        {
            Component acComp = aircraft as Component;
            Vector3 acPos = acComp != null ? acComp.transform.position : Vector3.zero;
            float headingDeg = acComp != null ? NormalizeAngle(acComp.transform.eulerAngles.y) : 0f;

            float speedMps = ReadFloat(_unitSpeedField, aircraft);
            float radarAltM = ReadFloat(_unitRadarAltField, aircraft);
            bool airborne = ReadBool(_acAirborneField, aircraft);
            bool gearDown = ReadBool(_acGearDeployedField, aircraft);
            bool paused = Time.timeScale <= 0.001f;

            int gunRounds;
            int missiles;
            string stores;
            ReadWeapons(aircraft, out gunRounds, out missiles, out stores);

            List<string> seekers;
            float? missileBearing;
            ReadIncomingMissiles(aircraft, acPos, out seekers, out missileBearing);

            int emitters;
            float? radarBearing;
            ReadRadarSources(aircraft, acPos, out emitters, out radarBearing);

            float? threatBearing = missileBearing.HasValue ? missileBearing : radarBearing;
            bool radarLock = HasRadarSeeker(seekers);

            string activeCm;
            int? flareCount;
            int? chaffCount;
            ReadCountermeasures(aircraft, out activeCm, out flareCount, out chaffCount);

            double epochSeconds = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;

            StringBuilder sb = new StringBuilder(512);
            sb.Append('{');
            AppendKeyNumber(sb, "timestamp", epochSeconds, false);
            AppendKeyString(sb, "aircraft", ReadAircraftName(aircraft), true);
            AppendKeyString(sb, "session", ReadSessionName(), true);
            AppendKeyBool(sb, "airborne", airborne, true);
            AppendKeyBool(sb, "paused", paused, true);
            AppendKeyBool(sb, "multiplayer", false, true);
            AppendKeyNumber(sb, "ias_kt", speedMps * MpsToKnots, true);
            AppendKeyNumber(sb, "altitude_agl_ft", radarAltM * MetersToFeet, true);
            AppendKeyNumber(sb, "heading_deg", headingDeg, true);
            AppendKeyBool(sb, "gear_down", gearDown, true);
            AppendKeyInt(sb, "gun_rounds", gunRounds, true);
            AppendKeyInt(sb, "missiles", missiles, true);
            AppendKeyString(sb, "stores", stores, true);
            AppendKeyStringArray(sb, "incoming_seekers", seekers, true);
            AppendKeyBool(sb, "radar_lock", radarLock, true);
            AppendKeyBool(sb, "radar_warning", radarLock, true);
            AppendKeyString(sb, "active_cm", activeCm, true);
            AppendKeyNullableInt(sb, "flare_count", flareCount, true);
            AppendKeyNullableInt(sb, "chaff_count", chaffCount, true);
            AppendKeyNullableNumber(sb, "threat_bearing_deg", threatBearing, true);
            AppendKeyInt(sb, "emitters", emitters, true);
            sb.Append('}');
            return sb.ToString();
        }

        private void ReadWeapons(object aircraft, out int gunRounds, out int missiles, out string stores)
        {
            gunRounds = 0;
            missiles = 0;
            List<string> storeParts = new List<string>();
            IEnumerable stations = _unitWeaponStationsField != null
                ? _unitWeaponStationsField.GetValue(aircraft) as IEnumerable
                : null;
            if (stations == null)
            {
                stores = string.Empty;
                return;
            }

            foreach (object station in stations)
            {
                if (station == null)
                {
                    continue;
                }
                int ammo = ReadInt(_wsAmmoField, station);
                object info = _wsWeaponInfoField != null ? _wsWeaponInfoField.GetValue(station) : null;
                if (info == null)
                {
                    continue;
                }
                bool isGun = ReadBool(_wiGunField, info);
                bool isMissile = ReadBool(_wiMissileField, info);
                if (isGun)
                {
                    gunRounds += Math.Max(0, ammo);
                }
                if (isMissile)
                {
                    missiles += Math.Max(0, ammo);
                }
                if (ammo > 0 && !isGun)
                {
                    string shortName = _wiShortNameField != null ? _wiShortNameField.GetValue(info) as string : null;
                    string fullName = _wiWeaponNameField != null ? _wiWeaponNameField.GetValue(info) as string : null;
                    string label = !string.IsNullOrWhiteSpace(shortName) ? shortName.Trim() : (fullName ?? string.Empty).Trim();
                    if (label.Length > 0)
                    {
                        storeParts.Add(ammo.ToString(CultureInfo.InvariantCulture) + "x " + label);
                    }
                }
            }

            stores = string.Join(", ", storeParts.ToArray());
        }

        private void ReadIncomingMissiles(
            object aircraft,
            Vector3 acPos,
            out List<string> seekers,
            out float? closestBearing)
        {
            seekers = new List<string>();
            closestBearing = null;
            object mw = _acMissileWarningField != null ? _acMissileWarningField.GetValue(aircraft) : null;
            if (mw == null || _mwKnownMissilesField == null)
            {
                return;
            }
            IEnumerable known = _mwKnownMissilesField.GetValue(mw) as IEnumerable;
            if (known == null)
            {
                return;
            }

            float bestDistSq = float.MaxValue;
            foreach (object missile in known)
            {
                if (missile == null)
                {
                    continue;
                }
                Component mComp = missile as Component;
                if (mComp == null)
                {
                    continue;
                }
                string seekerType = ReadSeekerType(missile);
                if (seekerType.Length > 0 && !seekers.Contains(seekerType))
                {
                    seekers.Add(seekerType);
                }
                Vector3 delta = mComp.transform.position - acPos;
                float distSq = delta.sqrMagnitude;
                if (distSq < bestDistSq)
                {
                    bestDistSq = distSq;
                    closestBearing = BearingDegrees(delta);
                }
            }
        }

        private static bool HasRadarSeeker(List<string> seekers)
        {
            for (int i = 0; i < seekers.Count; i++)
            {
                string seeker = seekers[i];
                if (seeker == "ARH" || seeker == "SARH" || seeker == "ARAD")
                {
                    return true;
                }
            }
            return false;
        }

        private string ReadSeekerType(object missile)
        {
            object seeker = _missileSeekerField != null ? _missileSeekerField.GetValue(missile) : null;
            if (seeker == null || _seekerGetTypeMethod == null)
            {
                return "Optical";
            }
            string raw = _seekerGetTypeMethod.Invoke(seeker, null) as string;
            if (string.IsNullOrWhiteSpace(raw))
            {
                return "Optical";
            }
            string upper = raw.Trim().ToUpperInvariant();
            if (upper.Contains("IR"))
            {
                return "IR";
            }
            if (upper.Contains("SARH"))
            {
                return "SARH";
            }
            if (upper.Contains("ARAD") || upper.Contains("ARM"))
            {
                return "ARAD";
            }
            if (upper.Contains("ARH") || upper.Contains("RADAR"))
            {
                return "ARH";
            }
            if (upper.Contains("LASER"))
            {
                return "Laser";
            }
            return "Optical";
        }

        private void ReadRadarSources(
            object aircraft,
            Vector3 acPos,
            out int emitters,
            out float? closestBearing)
        {
            emitters = 0;
            closestBearing = null;
            IEnumerable sources = _acKnownRadarSourcesField != null
                ? _acKnownRadarSourcesField.GetValue(aircraft) as IEnumerable
                : null;
            if (sources == null)
            {
                return;
            }

            float bestDistSq = float.MaxValue;
            foreach (object unit in sources)
            {
                Component uComp = unit as Component;
                if (uComp == null)
                {
                    continue;
                }
                emitters++;
                Vector3 delta = uComp.transform.position - acPos;
                float distSq = delta.sqrMagnitude;
                if (distSq < bestDistSq)
                {
                    bestDistSq = distSq;
                    closestBearing = BearingDegrees(delta);
                }
            }
        }

        private void ReadCountermeasures(
            object aircraft,
            out string activeCm,
            out int? flareCount,
            out int? chaffCount)
        {
            activeCm = string.Empty;
            flareCount = null;
            chaffCount = null;

            object cmMgr = _acCountermeasureManagerField != null
                ? _acCountermeasureManagerField.GetValue(aircraft)
                : null;
            if (cmMgr == null)
            {
                return;
            }

            if (_cmGetActiveMethod != null)
            {
                object activeObj = _cmGetActiveMethod.Invoke(cmMgr, null);
                activeCm = ClassifyCountermeasure(activeObj);
            }

            IEnumerable stations = _cmStationsField != null
                ? _cmStationsField.GetValue(cmMgr) as IEnumerable
                : null;
            if (stations == null)
            {
                return;
            }

            foreach (object station in stations)
            {
                if (station == null)
                {
                    continue;
                }
                IEnumerable cms = ExtractStationCountermeasures(station);
                if (cms == null)
                {
                    continue;
                }
                foreach (object cm in cms)
                {
                    string kind = ClassifyCountermeasure(cm);
                    int ammo = ReadInt(_cmAmmoField, cm);
                    if (kind == "flares")
                    {
                        flareCount = (flareCount ?? 0) + Math.Max(0, ammo);
                    }
                    else if (kind == "chaff")
                    {
                        chaffCount = (chaffCount ?? 0) + Math.Max(0, ammo);
                    }
                }
            }
        }

        private static IEnumerable ExtractStationCountermeasures(object station)
        {
            Type stType = station.GetType();
            FieldInfo listField = stType.GetField("countermeasures", AnyMember);
            if (listField != null)
            {
                return listField.GetValue(station) as IEnumerable;
            }
            FieldInfo singleField = stType.GetField("countermeasure", AnyMember);
            if (singleField != null)
            {
                object single = singleField.GetValue(station);
                return single != null ? new[] { single } : null;
            }
            return null;
        }

        private string ClassifyCountermeasure(object cm)
        {
            if (cm == null)
            {
                return string.Empty;
            }
            string typeName = cm.GetType().Name.ToLowerInvariant();
            string display = _cmDisplayNameField != null
                ? ((_cmDisplayNameField.GetValue(cm) as string) ?? string.Empty).ToLowerInvariant()
                : string.Empty;
            string combined = typeName + " " + display;
            if (combined.Contains("flare"))
            {
                return "flares";
            }
            if (combined.Contains("jam"))
            {
                return "jammer";
            }
            if (combined.Contains("chaff"))
            {
                return "chaff";
            }
            return string.Empty;
        }

        private static float ReadFloat(FieldInfo field, object target)
        {
            if (field == null)
            {
                return 0f;
            }
            object val = field.GetValue(target);
            if (val is float f && !float.IsNaN(f) && !float.IsInfinity(f))
            {
                return f;
            }
            return 0f;
        }

        private static int ReadInt(FieldInfo field, object target)
        {
            if (field == null)
            {
                return 0;
            }
            object val = field.GetValue(target);
            return val is int i ? i : 0;
        }

        private static bool ReadBool(FieldInfo field, object target)
        {
            if (field == null)
            {
                return false;
            }
            object val = field.GetValue(target);
            return val is bool b && b;
        }

        private static float NormalizeAngle(float deg)
        {
            float mod = deg % 360f;
            return mod < 0f ? mod + 360f : mod;
        }

        private static float BearingDegrees(Vector3 delta)
        {
            float rad = Mathf.Atan2(delta.x, delta.z);
            return NormalizeAngle(rad * Mathf.Rad2Deg);
        }

        private static void WriteAtomicJson(string path, string json)
        {
            string tmpPath = path + ".tmp";
            File.WriteAllText(tmpPath, json, new UTF8Encoding(false));
            if (File.Exists(path))
            {
                File.Replace(tmpPath, path, null);
            }
            else
            {
                File.Move(tmpPath, path);
            }
        }

        private void RemoveTelemetryFileQuietly()
        {
            try
            {
                if (!string.IsNullOrEmpty(_telemetryPath) && File.Exists(_telemetryPath))
                {
                    File.Delete(_telemetryPath);
                }
            }
            catch
            {
                // Ignore cleanup races on shutdown.
            }
        }

        private static void AppendKey(StringBuilder sb, string key, bool comma)
        {
            if (comma)
            {
                sb.Append(',');
            }
            sb.Append('"').Append(key).Append("\":");
        }

        private static void AppendKeyString(StringBuilder sb, string key, string value, bool comma)
        {
            AppendKey(sb, key, comma);
            AppendEscapedString(sb, value ?? string.Empty);
        }

        private static void AppendKeyBool(StringBuilder sb, string key, bool value, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append(value ? "true" : "false");
        }

        private static void AppendKeyInt(StringBuilder sb, string key, int value, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append(value.ToString(CultureInfo.InvariantCulture));
        }

        private static void AppendKeyNullableInt(StringBuilder sb, string key, int? value, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append(value.HasValue ? value.Value.ToString(CultureInfo.InvariantCulture) : "null");
        }

        private static void AppendKeyNumber(StringBuilder sb, string key, double value, bool comma)
        {
            AppendKey(sb, key, comma);
            if (double.IsNaN(value) || double.IsInfinity(value))
            {
                sb.Append("null");
            }
            else
            {
                sb.Append(Math.Round(value, 2).ToString(CultureInfo.InvariantCulture));
            }
        }

        private static void AppendKeyNullableNumber(StringBuilder sb, string key, float? value, bool comma)
        {
            AppendKey(sb, key, comma);
            if (!value.HasValue || float.IsNaN(value.Value) || float.IsInfinity(value.Value))
            {
                sb.Append("null");
            }
            else
            {
                sb.Append(Math.Round(value.Value, 1).ToString(CultureInfo.InvariantCulture));
            }
        }

        private static void AppendKeyStringArray(StringBuilder sb, string key, List<string> values, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append('[');
            for (int i = 0; i < values.Count; i++)
            {
                if (i > 0)
                {
                    sb.Append(',');
                }
                AppendEscapedString(sb, values[i]);
            }
            sb.Append(']');
        }

        private static void AppendEscapedString(StringBuilder sb, string text)
        {
            sb.Append('"');
            for (int i = 0; i < text.Length; i++)
            {
                char c = text[i];
                switch (c)
                {
                    case '"':
                        sb.Append("\\\"");
                        break;
                    case '\\':
                        sb.Append("\\\\");
                        break;
                    case '\n':
                        sb.Append("\\n");
                        break;
                    case '\r':
                        sb.Append("\\r");
                        break;
                    case '\t':
                        sb.Append("\\t");
                        break;
                    default:
                        if (c < 0x20)
                        {
                            sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        }
                        else
                        {
                            sb.Append(c);
                        }
                        break;
                }
            }
            sb.Append('"');
        }
    }
}
