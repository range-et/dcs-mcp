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

        private const float SampleIntervalSeconds = 0.05f; // 20 Hz + immediate missile-change flush
        private const float HudPollIntervalSeconds = 0.15f;
        private const float MpsToKnots = 1.943844f;
        private const float MetersToFeet = 3.28084f;
        private const BindingFlags AnyMember = TelemetryHelpers.AnyMember;

        private string _telemetryPath = string.Empty;
        private string _hudBannerPath = string.Empty;
        private string _hudStatusPath = string.Empty;
        private float _nextSampleUnscaledTime;
        private float _nextHudPollUnscaledTime;
        private int _lastMissileCount = -1;
        private bool _reflectionReady;
        private bool _multiplayerDisabled;
        private string _hudSeenId = string.Empty;
        private string _hudTitle = string.Empty;
        private string _hudBody = string.Empty;
        private string _hudTone = "ok";
        private float _hudExpiresAt;
        private readonly List<KeyValuePair<string, string>> _hudHistory = new List<KeyValuePair<string, string>>();
        private string _statusTone = "ok";
        private string _statusText = string.Empty;
        private Texture2D _hudBgTex;
        private Texture2D _hudPillTex;
        private GUIStyle _pillStyle;
        private GUIStyle _titleStyle;
        private GUIStyle _bodyStyle;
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
            _hudBannerPath = Path.Combine(dir, "hud-banner.txt");
            _hudStatusPath = Path.Combine(dir, "hud-status.txt");
            Logger.LogInfo("Joker read-only telemetry initialized (single-player only, 20 Hz + HUD): " + _telemetryPath);
        }

        private void OnDestroy()
        {
            RemoveTelemetryFileQuietly();
            if (_hudBgTex != null)
            {
                Destroy(_hudBgTex);
                _hudBgTex = null;
            }
            if (_hudPillTex != null)
            {
                Destroy(_hudPillTex);
                _hudPillTex = null;
            }
        }

        private void PollHudFiles(float now)
        {
            if (now < _nextHudPollUnscaledTime)
            {
                return;
            }
            _nextHudPollUnscaledTime = now + HudPollIntervalSeconds;
            if (_hudExpiresAt > 0f && now >= _hudExpiresAt)
            {
                _hudBody = string.Empty;
                _hudTitle = string.Empty;
                _hudExpiresAt = 0f;
            }
            try
            {
                if (!string.IsNullOrEmpty(_hudStatusPath) && File.Exists(_hudStatusPath))
                {
                    TelemetryHelpers.HudStatusData st = TelemetryHelpers.ParseHudStatusWire(
                        File.ReadAllText(_hudStatusPath, TelemetryHelpers.Utf8NoBom));
                    if (st != null)
                    {
                        _statusTone = st.Tone;
                        _statusText = st.Text;
                    }
                }
                else
                {
                    _statusText = string.Empty;
                }
                if (!string.IsNullOrEmpty(_hudBannerPath) && File.Exists(_hudBannerPath))
                {
                    TelemetryHelpers.HudBannerData bd = TelemetryHelpers.ParseHudBannerWire(
                        File.ReadAllText(_hudBannerPath, TelemetryHelpers.Utf8NoBom));
                    if (bd != null && !string.Equals(bd.Id, _hudSeenId, StringComparison.Ordinal))
                    {
                        _hudSeenId = bd.Id;
                        if (bd.TtlSeconds <= 0)
                        {
                            _hudBody = string.Empty;
                            _hudTitle = string.Empty;
                            _hudHistory.Clear();
                            _hudExpiresAt = 0f;
                        }
                        else
                        {
                            _hudTone = bd.Tone;
                            _hudTitle = bd.Title;
                            _hudBody = bd.Body;
                            if (bd.TtlSeconds >= 120)
                            {
                                string role = ClassifyHudRole(bd.Tone, bd.Title, bd.Body);
                                string lbl = string.IsNullOrEmpty(bd.Title) ? "JOKER" : bd.Title;
                                _hudHistory.Add(new KeyValuePair<string, string>(role, lbl + ": " + bd.Body));
                                while (_hudHistory.Count > 6)
                                {
                                    _hudHistory.RemoveAt(0);
                                }
                                _hudExpiresAt = 0f;
                            }
                            else
                            {
                                _hudHistory.Clear();
                                _hudExpiresAt = now + bd.TtlSeconds;
                            }
                        }
                    }
                }
            }
            catch
            {
                // Ignore transient file-replacement races.
            }
        }

        private static string ClassifyHudRole(string tone, string title, string body)
        {
            string t = (title ?? string.Empty).ToLowerInvariant();
            string b = (body ?? string.Empty).ToLowerInvariant();
            if (tone == "error" || t.Contains("cms") || t.Contains("alert") || t.Contains("block")
                || t.Contains("warn") || b.Contains("missile launch") || b.Contains("spiked"))
            {
                return "alert";
            }
            if (t == "you" || t == "pilot" || t == "mic" || t.Contains("heard") || t.Contains("voice"))
            {
                return "pilot";
            }
            if (t.Contains("cmd") || t.Contains("exec") || t.Contains("coach") || t.Contains("box")
                || b.Contains("[cmd]") || b.Contains("boxed "))
            {
                return "cmd";
            }
            if (tone == "thinking" || tone == "listening")
            {
                return "info";
            }
            return tone == "warn" ? "alert" : "joker";
        }

        private static Color RoleColor(string role)
        {
            switch (role)
            {
                case "pilot":
                    return new Color(0.36f, 0.88f, 0.96f, 1f);
                case "cmd":
                    return new Color(0.96f, 0.73f, 0.22f, 1f);
                case "alert":
                    return new Color(0.95f, 0.36f, 0.33f, 1f);
                case "info":
                    return new Color(0.42f, 0.69f, 1.00f, 1f);
                default:
                    return new Color(0.49f, 0.88f, 0.63f, 1f);
            }
        }

        private static Color ToneColor(string tone)
        {
            switch (tone)
            {
                case "listening":
                case "warn":
                case "error":
                    return new Color(0.88f, 0.64f, 0.10f, 1f);
                case "thinking":
                    return new Color(0.21f, 0.53f, 0.91f, 1f);
                default:
                    return new Color(0.18f, 0.64f, 0.37f, 1f);
            }
        }

        private void EnsureGuiStyles()
        {
            if (_hudBgTex == null)
            {
                _hudBgTex = new Texture2D(1, 1);
                _hudBgTex.SetPixel(0, 0, new Color(0.05f, 0.05f, 0.05f, 0.84f));
                _hudBgTex.Apply();
            }
            if (_hudPillTex == null)
            {
                _hudPillTex = new Texture2D(1, 1);
                _hudPillTex.SetPixel(0, 0, new Color(0.08f, 0.08f, 0.08f, 0.88f));
                _hudPillTex.Apply();
            }
            if (_pillStyle == null)
            {
                _pillStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 14,
                    fontStyle = FontStyle.Bold,
                    alignment = TextAnchor.MiddleCenter,
                    padding = new RectOffset(12, 12, 4, 4),
                };
                _pillStyle.normal.background = _hudPillTex;
            }
            if (_titleStyle == null)
            {
                _titleStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 15,
                    fontStyle = FontStyle.Bold,
                    wordWrap = false,
                    padding = new RectOffset(12, 12, 6, 2),
                };
            }
            if (_bodyStyle == null)
            {
                _bodyStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 15,
                    wordWrap = true,
                    padding = new RectOffset(12, 12, 2, 8),
                };
                _bodyStyle.normal.textColor = new Color(0.95f, 0.94f, 0.91f, 1f);
            }
        }

        private void OnGUI()
        {
            if (_multiplayerDisabled || (string.IsNullOrEmpty(_statusText) && string.IsNullOrEmpty(_hudBody)))
            {
                return;
            }
            EnsureGuiStyles();
            float y = 10f;
            if (!string.IsNullOrEmpty(_statusText))
            {
                _pillStyle.normal.textColor = ToneColor(_statusTone);
                GUIContent pillContent = new GUIContent(_statusText);
                Vector2 sz = _pillStyle.CalcSize(pillContent);
                float pw = Mathf.Clamp(sz.x + 16f, 180f, 520f);
                Rect pr = new Rect((Screen.width - pw) * 0.5f, y, pw, 26f);
                GUI.Label(pr, pillContent, _pillStyle);
                y += 32f;
            }
            if (_hudHistory.Count > 0)
            {
                float bw = Mathf.Min(920f, Screen.width - 40f);
                float bx = (Screen.width - bw) * 0.5f;
                float[] rowHeights = new float[_hudHistory.Count];
                float totalBodyH = 0f;
                for (int i = 0; i < _hudHistory.Count; i++)
                {
                    rowHeights[i] = Mathf.Clamp(
                        _bodyStyle.CalcHeight(new GUIContent(_hudHistory[i].Value), bw - 8f),
                        22f,
                        56f);
                    totalBodyH += rowHeights[i] + 2f;
                }
                float totalH = 26f + totalBodyH + 8f;
                GUI.DrawTexture(new Rect(bx, y, bw, totalH), _hudBgTex);
                string topRole = _hudHistory[_hudHistory.Count - 1].Key;
                _titleStyle.normal.textColor = RoleColor(topRole);
                GUI.Label(new Rect(bx, y, bw, 26f), string.IsNullOrEmpty(_hudTitle) ? "JOKER" : _hudTitle, _titleStyle);
                float ry = y + 26f;
                for (int i = 0; i < _hudHistory.Count; i++)
                {
                    _bodyStyle.normal.textColor = RoleColor(_hudHistory[i].Key);
                    GUI.Label(new Rect(bx, ry, bw, rowHeights[i] + 2f), _hudHistory[i].Value, _bodyStyle);
                    ry += rowHeights[i] + 2f;
                }
            }
            else if (!string.IsNullOrEmpty(_hudBody))
            {
                float bw = Mathf.Min(920f, Screen.width - 40f);
                float bx = (Screen.width - bw) * 0.5f;
                GUIContent bodyContent = new GUIContent(_hudBody);
                float bodyH = Mathf.Clamp(_bodyStyle.CalcHeight(bodyContent, bw - 8f), 26f, 220f);
                float totalH = 26f + bodyH + 6f;
                GUI.DrawTexture(new Rect(bx, y, bw, totalH), _hudBgTex);
                string role = ClassifyHudRole(_hudTone, _hudTitle, _hudBody);
                _titleStyle.normal.textColor = RoleColor(role);
                _bodyStyle.normal.textColor = RoleColor(role);
                GUI.Label(new Rect(bx, y, bw, 26f), string.IsNullOrEmpty(_hudTitle) ? "JOKER" : _hudTitle, _titleStyle);
                GUI.Label(new Rect(bx, y + 24f, bw, bodyH + 4f), bodyContent, _bodyStyle);
            }
        }

        private int PeekMissileCount(object aircraft)
        {
            object mw = ReadMemberValue(_acMissileWarningField, aircraft);
            if (!IsUnityAlive(mw))
            {
                return 0;
            }
            IEnumerable known = ReadMemberValue(_mwKnownMissilesField, mw) as IEnumerable;
            if (known == null)
            {
                return 0;
            }
            int count = 0;
            foreach (object m in known)
            {
                if (IsUnityAlive(m))
                {
                    count++;
                }
            }
            return count;
        }

        private void Update()
        {
            if (_multiplayerDisabled)
            {
                return;
            }

            float now = Time.unscaledTime;
            PollHudFiles(now);

            if (!_reflectionReady && !TryBindGameTypes())
            {
                return;
            }

            bool due = now >= _nextSampleUnscaledTime;
            object cachedAircraft = null;
            if (!due)
            {
                try
                {
                    if (string.Equals(ReadGameStateName(), "SinglePlayer", StringComparison.OrdinalIgnoreCase))
                    {
                        cachedAircraft = TryGetLocalAircraft();
                        if (cachedAircraft != null)
                        {
                            int curMissiles = PeekMissileCount(cachedAircraft);
                            if (curMissiles != _lastMissileCount)
                            {
                                _lastMissileCount = curMissiles;
                                due = true;
                            }
                        }
                    }
                }
                catch
                {
                    return;
                }
            }
            if (!due)
            {
                return;
            }
            _nextSampleUnscaledTime = now + SampleIntervalSeconds;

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
                    _lastMissileCount = -1;
                    RemoveTelemetryFileQuietly();
                    return;
                }

                object aircraft = cachedAircraft ?? TryGetLocalAircraft();
                if (aircraft == null)
                {
                    _lastMissileCount = -1;
                    RemoveTelemetryFileQuietly();
                    return;
                }

                _lastMissileCount = PeekMissileCount(aircraft);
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
