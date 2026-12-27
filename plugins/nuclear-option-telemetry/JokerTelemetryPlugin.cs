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
        private const BindingFlags AnyMember = TelemetryHelpers.AnyMember;

        private string _telemetryPath = string.Empty;
        private float _nextSampleUnscaledTime;
        private bool _reflectionReady;
        private bool _multiplayerDisabled;
        private readonly Dictionary<Type, MemberInfo> _missionNameCache = new Dictionary<Type, MemberInfo>();
        private readonly Dictionary<Type, MemberInfo> _stationCmsListCache = new Dictionary<Type, MemberInfo>();
        private readonly Dictionary<Type, MemberInfo> _stationCmsSingleCache = new Dictionary<Type, MemberInfo>();

        // Cached reflection handles into Assembly-CSharp (strictly read-only access).
        private PropertyInfo _gmGameStateProp;
        private MethodInfo _gmGetLocalAircraftMethod;
        private PropertyInfo _mmCurrentMissionProp;

        private PropertyInfo _acDefinitionProp;
        private MemberInfo _acAirborneField;
        private MemberInfo _acGearDeployedField;
        private MemberInfo _acMissileWarningField;
        private MemberInfo _acKnownRadarSourcesField;
        private MemberInfo _acCountermeasureManagerField;
        private MemberInfo _unitSpeedField;
        private MemberInfo _unitRadarAltField;
        private MemberInfo _unitWeaponStationsField;
        private MemberInfo _unitNameField;

        private MemberInfo _defUnitNameField;
        private MemberInfo _defCodeField;

        private MemberInfo _mwKnownMissilesField;
        private MemberInfo _missileSeekerField;
        private MethodInfo _seekerGetTypeMethod;

        private MethodInfo _cmGetActiveMethod;
        private MemberInfo _cmStationsField;
        private MemberInfo _cmDisplayNameField;
        private MemberInfo _cmAmmoField;

        private MemberInfo _wsAmmoField;
        private MemberInfo _wsWeaponInfoField;
        private MemberInfo _wiGunField;
        private MemberInfo _wiMissileField;
        private MemberInfo _wiShortNameField;
        private MemberInfo _wiWeaponNameField;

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

            try
            {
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
            List<string> missing = new List<string>();
            _acAirborneField = ResolveMember(acType, "airborne", missing);
            _acGearDeployedField = ResolveMember(acType, "gearDeployed", missing);
            _acMissileWarningField = ResolveMember(acType, "missileWarning", missing);
            _acKnownRadarSourcesField = ResolveMember(acType, "knownRadarSources", missing);
            _acCountermeasureManagerField = ResolveMember(acType, "countermeasureManager", missing);

            _unitSpeedField = ResolveMember(unitType, "speed", missing);
            _unitRadarAltField = ResolveMember(unitType, "radarAlt", missing);
            _unitWeaponStationsField = ResolveMember(unitType, "weaponStations", missing);
            _unitNameField = ResolveMember(unitType, "unitName", missing);

            Type unitDefType = gameAsm.GetType("UnitDefinition");
            if (unitDefType != null)
            {
                _defUnitNameField = ResolveMember(unitDefType, "unitName", missing);
                _defCodeField = ResolveMember(unitDefType, "code", missing);
            }

            Type mwType = gameAsm.GetType("MissileWarning");
            if (mwType != null)
            {
                _mwKnownMissilesField = ResolveMember(mwType, "knownMissiles", missing);
            }

            Type missileType = gameAsm.GetType("Missile");
            if (missileType != null)
            {
                _missileSeekerField = ResolveMember(missileType, "seeker", missing);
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
                _cmStationsField = ResolveMember(cmMgrType, "countermeasureStations", missing);
            }

            Type cmType = gameAsm.GetType("Countermeasure");
            if (cmType != null)
            {
                _cmDisplayNameField = ResolveMember(cmType, "displayName", missing);
                _cmAmmoField = ResolveMember(cmType, "ammo", missing);
            }

            Type wsType = gameAsm.GetType("WeaponStation");
            if (wsType != null)
            {
                _wsAmmoField = ResolveMember(wsType, "Ammo", missing);
                _wsWeaponInfoField = ResolveMember(wsType, "WeaponInfo", missing);
            }

            Type wiType = gameAsm.GetType("WeaponInfo");
            if (wiType != null)
            {
                _wiGunField = ResolveMember(wiType, "gun", missing);
                _wiMissileField = ResolveMember(wiType, "missile", missing);
                _wiShortNameField = ResolveMember(wiType, "shortName", missing);
                _wiWeaponNameField = ResolveMember(wiType, "weaponName", missing);
            }

            _reflectionReady = _gmGameStateProp != null && _gmGetLocalAircraftMethod != null;
            if (_reflectionReady && missing.Count > 0)
            {
                Logger.LogWarning(
                    "Joker telemetry missing optional Nuclear Option members: "
                    + string.Join(", ", missing.ToArray()));
            }
            return _reflectionReady;
        }

        private static MemberInfo ResolveMember(Type type, string name, List<string> missing)
        {
            return TelemetryHelpers.ResolveMember(type, name, missing);
        }

        private static bool IsUnityAlive(object obj)
        {
            if (ReferenceEquals(obj, null))
            {
                return false;
            }
            return !(obj is UnityEngine.Object uo && uo == null);
        }

        private static object ReadMemberValue(MemberInfo member, object target)
        {
            return TelemetryHelpers.ReadMemberValue(member, target, IsUnityAlive);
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
                    return TelemetryHelpers.ReadCachedMissionName(mission, _missionNameCache, IsUnityAlive);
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
            if (IsUnityAlive(def))
            {
                string unitName = ReadMemberValue(_defUnitNameField, def) as string;
                if (!string.IsNullOrWhiteSpace(unitName))
                {
                    return unitName.Trim();
                }
                string code = ReadMemberValue(_defCodeField, def) as string;
                if (!string.IsNullOrWhiteSpace(code))
                {
                    return code.Trim();
                }
            }
            string fallback = ReadMemberValue(_unitNameField, aircraft) as string;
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
            IEnumerable stations = ReadMemberValue(_unitWeaponStationsField, aircraft) as IEnumerable;
            if (stations == null)
            {
                stores = string.Empty;
                return;
            }

            foreach (object station in stations)
            {
                if (!IsUnityAlive(station))
                {
                    continue;
                }
                int ammo = ReadInt(_wsAmmoField, station);
                object info = ReadMemberValue(_wsWeaponInfoField, station);
                if (!IsUnityAlive(info))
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
                    string shortName = ReadMemberValue(_wiShortNameField, info) as string;
                    string fullName = ReadMemberValue(_wiWeaponNameField, info) as string;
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
            object mw = ReadMemberValue(_acMissileWarningField, aircraft);
            if (!IsUnityAlive(mw) || _mwKnownMissilesField == null)
            {
                return;
            }
            IEnumerable known = ReadMemberValue(_mwKnownMissilesField, mw) as IEnumerable;
            if (known == null)
            {
                return;
            }

            float bestDistSq = float.MaxValue;
            foreach (object missile in known)
            {
                if (!IsUnityAlive(missile))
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
            return TelemetryHelpers.HasRadarSeeker(seekers);
        }

        private string ReadSeekerType(object missile)
        {
            object seeker = ReadMemberValue(_missileSeekerField, missile);
            if (!IsUnityAlive(seeker) || _seekerGetTypeMethod == null)
            {
                return "Optical";
            }
            string raw = _seekerGetTypeMethod.Invoke(seeker, null) as string;
            return TelemetryHelpers.ClassifySeekerRaw(raw);
        }

        private void ReadRadarSources(
            object aircraft,
            Vector3 acPos,
            out int emitters,
            out float? closestBearing)
        {
            emitters = 0;
            closestBearing = null;
            IEnumerable sources = ReadMemberValue(_acKnownRadarSourcesField, aircraft) as IEnumerable;
            if (sources == null)
            {
                return;
            }

            float bestDistSq = float.MaxValue;
            foreach (object unit in sources)
            {
                if (!IsUnityAlive(unit))
                {
                    continue;
                }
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

            object cmMgr = ReadMemberValue(_acCountermeasureManagerField, aircraft);
            if (!IsUnityAlive(cmMgr))
            {
                return;
            }

            if (_cmGetActiveMethod != null)
            {
                object activeObj = _cmGetActiveMethod.Invoke(cmMgr, null);
                activeCm = ClassifyCountermeasure(activeObj);
            }

            IEnumerable stations = ReadMemberValue(_cmStationsField, cmMgr) as IEnumerable;
            if (stations == null)
            {
                return;
            }

            foreach (object station in stations)
            {
                if (!IsUnityAlive(station))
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
                    if (!IsUnityAlive(cm))
                    {
                        continue;
                    }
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

        private IEnumerable ExtractStationCountermeasures(object station)
        {
            return TelemetryHelpers.ExtractStationCountermeasures(
                station,
                _stationCmsListCache,
                _stationCmsSingleCache,
                IsUnityAlive);
        }

        private string ClassifyCountermeasure(object cm)
        {
            return TelemetryHelpers.ClassifyCountermeasure(cm, _cmDisplayNameField, IsUnityAlive);
        }

        private static float ReadFloat(MemberInfo member, object target)
        {
            return TelemetryHelpers.ReadFloat(member, target, IsUnityAlive);
        }

        private static int ReadInt(MemberInfo member, object target)
        {
            return TelemetryHelpers.ReadInt(member, target, IsUnityAlive);
        }

        private static bool ReadBool(MemberInfo member, object target)
        {
            return TelemetryHelpers.ReadBool(member, target, IsUnityAlive);
        }

        private static float NormalizeAngle(float deg)
        {
            return TelemetryHelpers.NormalizeAngle(deg);
        }

        private static float BearingDegrees(Vector3 delta)
        {
            float rad = Mathf.Atan2(delta.x, delta.z);
            return NormalizeAngle(rad * Mathf.Rad2Deg);
        }

        private static void WriteAtomicJson(string path, string json)
        {
            TelemetryHelpers.WriteAtomicJson(path, json);
        }

        private void RemoveTelemetryFileQuietly()
        {
            try
            {
                if (!string.IsNullOrEmpty(_telemetryPath))
                {
                    if (File.Exists(_telemetryPath))
                    {
                        File.Delete(_telemetryPath);
                    }
                    string tmpPath = _telemetryPath + ".tmp";
                    if (File.Exists(tmpPath))
                    {
                        File.Delete(tmpPath);
                    }
                }
            }
            catch
            {
                // Ignore cleanup races on shutdown.
            }
        }

        private static void AppendKeyString(StringBuilder sb, string key, string value, bool comma)
        {
            TelemetryHelpers.AppendKeyString(sb, key, value, comma);
        }

        private static void AppendKeyBool(StringBuilder sb, string key, bool value, bool comma)
        {
            TelemetryHelpers.AppendKeyBool(sb, key, value, comma);
        }

        private static void AppendKeyInt(StringBuilder sb, string key, int value, bool comma)
        {
            TelemetryHelpers.AppendKeyInt(sb, key, value, comma);
        }

        private static void AppendKeyNullableInt(StringBuilder sb, string key, int? value, bool comma)
        {
            TelemetryHelpers.AppendKeyNullableInt(sb, key, value, comma);
        }

        private static void AppendKeyNumber(StringBuilder sb, string key, double value, bool comma)
        {
            TelemetryHelpers.AppendKeyNumber(sb, key, value, comma);
        }

        private static void AppendKeyNullableNumber(StringBuilder sb, string key, float? value, bool comma)
        {
            TelemetryHelpers.AppendKeyNullableNumber(sb, key, value, comma);
        }

        private static void AppendKeyStringArray(StringBuilder sb, string key, List<string> values, bool comma)
        {
            TelemetryHelpers.AppendKeyStringArray(sb, key, values, comma);
        }
    }
}
