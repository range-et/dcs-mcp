// SPDX-License-Identifier: GPL-3.0-or-later
// Standalone zero-dependency unit tests for JokerTelemetry.TelemetryHelpers.

using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;

namespace JokerTelemetry.Tests
{
    internal static class Program
    {
        private static int _passed;
        private static int _failed;

        private sealed class SampleFields
        {
            public string Name = "  Operation Escalation  ";
            private float speed = 123.5f;
            public float nanSpeed = float.NaN;
            public float infSpeed = float.PositiveInfinity;
            public int ammo = 42;
            public bool airborne = true;
            public object[] countermeasures = new object[] { "flare_a", "chaff_b" };
            public float Unused() => speed;
        }

        private sealed class SampleProperties
        {
            public string Name { get; } = "Carrier Ops";
            public object countermeasure { get; } = new FlareDisp();
        }

        private sealed class BlankMission
        {
            public string Name => "   ";
        }

        private sealed class EmptyStation
        {
        }

        private sealed class NullSingleStation
        {
            public object countermeasure = null;
        }

        private sealed class FlareDisp
        {
            public string displayName = "IR Flare";
        }

        private sealed class JammerPod
        {
            public string displayName = "ECM Jammer";
        }

        private sealed class GenericUnit
        {
            public string displayName = "Chaff Bucket";
        }

        private sealed class UnknownDisp
        {
            public string displayName = "Smoke Pod";
        }

        private static void Check(bool condition, string name)
        {
            if (condition)
            {
                _passed++;
            }
            else
            {
                _failed++;
                Console.Error.WriteLine("FAIL: " + name);
            }
        }

        private static void TestResolveAndReadMember()
        {
            List<string> missing = new List<string>();
            MemberInfo fName = TelemetryHelpers.ResolveMember(typeof(SampleFields), "Name", missing);
            MemberInfo fPriv = TelemetryHelpers.ResolveMember(typeof(SampleFields), "speed", missing);
            MemberInfo pName = TelemetryHelpers.ResolveMember(typeof(SampleProperties), "Name", missing);
            MemberInfo absent = TelemetryHelpers.ResolveMember(typeof(SampleFields), "doesNotExist", missing);
            MemberInfo nullType = TelemetryHelpers.ResolveMember(null, "Name", missing);
            MemberInfo emptyName = TelemetryHelpers.ResolveMember(typeof(SampleFields), "", missing);

            Check(fName is FieldInfo, "ResolveMember finds public field");
            Check(fPriv is FieldInfo, "ResolveMember finds private field");
            Check(pName is PropertyInfo, "ResolveMember falls back to property");
            Check(absent == null, "ResolveMember returns null for missing member");
            Check(nullType == null && emptyName == null, "ResolveMember guards null type / empty name");
            Check(missing.Count == 1 && missing[0] == "SampleFields.doesNotExist", "ResolveMember records missing member name");

            SampleFields sf = new SampleFields();
            SampleProperties sp = new SampleProperties();
            Check((string)TelemetryHelpers.ReadMemberValue(fName, sf) == "  Operation Escalation  ", "ReadMemberValue reads field");
            Check((string)TelemetryHelpers.ReadMemberValue(pName, sp) == "Carrier Ops", "ReadMemberValue reads property");
            Check(TelemetryHelpers.ReadMemberValue(null, sf) == null, "ReadMemberValue null member");
            Check(TelemetryHelpers.ReadMemberValue(fName, null) == null, "ReadMemberValue null target");
            Check(TelemetryHelpers.ReadMemberValue(fName, sf, _ => false) == null, "ReadMemberValue dead Unity target");
            MethodInfo method = typeof(SampleFields).GetMethod("Unused");
            Check(TelemetryHelpers.ReadMemberValue(method, sf) == null, "ReadMemberValue ignores MethodInfo");

            Check(Math.Abs(TelemetryHelpers.ReadFloat(fPriv, sf) - 123.5f) < 0.001f, "ReadFloat reads valid float");
            Check(TelemetryHelpers.ReadFloat(TelemetryHelpers.ResolveMember(typeof(SampleFields), "nanSpeed", null), sf) == 0f, "ReadFloat clamps NaN to 0");
            Check(TelemetryHelpers.ReadFloat(TelemetryHelpers.ResolveMember(typeof(SampleFields), "infSpeed", null), sf) == 0f, "ReadFloat clamps Infinity to 0");
            Check(TelemetryHelpers.ReadFloat(fName, sf) == 0f, "ReadFloat returns 0 for non-float");
            Check(TelemetryHelpers.ReadInt(TelemetryHelpers.ResolveMember(typeof(SampleFields), "ammo", null), sf) == 42, "ReadInt reads int");
            Check(TelemetryHelpers.ReadInt(fName, sf) == 0, "ReadInt returns 0 for non-int");
            Check(TelemetryHelpers.ReadBool(TelemetryHelpers.ResolveMember(typeof(SampleFields), "airborne", null), sf), "ReadBool reads true");
            Check(!TelemetryHelpers.ReadBool(fName, sf), "ReadBool returns false for non-bool");
        }

        private static void TestCaches()
        {
            Dictionary<Type, MemberInfo> missionCache = new Dictionary<Type, MemberInfo>();
            Check(TelemetryHelpers.ReadCachedMissionName(new SampleFields(), missionCache) == "Operation Escalation", "Mission cache trims field name");
            Check(TelemetryHelpers.ReadCachedMissionName(new SampleProperties(), missionCache) == "Carrier Ops", "Mission cache reads property name");
            Check(TelemetryHelpers.ReadCachedMissionName(new BlankMission(), missionCache) == "singleplayer", "Mission cache falls back on whitespace");
            Check(TelemetryHelpers.ReadCachedMissionName(new EmptyStation(), missionCache) == "singleplayer", "Mission cache handles missing Name member");
            Check(TelemetryHelpers.ReadCachedMissionName(null, missionCache) == "singleplayer", "Mission cache handles null mission");
            Check(missionCache.Count == 4, "Mission cache stores resolved/null entries per type");
            // Second read hits cache directly
            Check(TelemetryHelpers.ReadCachedMissionName(new SampleProperties(), missionCache) == "Carrier Ops", "Mission cache hit succeeds");

            Dictionary<Type, MemberInfo> listCache = new Dictionary<Type, MemberInfo>();
            Dictionary<Type, MemberInfo> singleCache = new Dictionary<Type, MemberInfo>();

            IEnumerable fromList = TelemetryHelpers.ExtractStationCountermeasures(new SampleFields(), listCache, singleCache);
            int listCount = 0;
            if (fromList != null)
            {
                foreach (object _ in fromList)
                {
                    listCount++;
                }
            }
            Check(listCount == 2, "Station cache extracts countermeasures list");

            IEnumerable fromSingle = TelemetryHelpers.ExtractStationCountermeasures(new SampleProperties(), listCache, singleCache);
            int singleCount = 0;
            if (fromSingle != null)
            {
                foreach (object _ in fromSingle)
                {
                    singleCount++;
                }
            }
            Check(singleCount == 1, "Station cache wraps single countermeasure");
            Check(TelemetryHelpers.ExtractStationCountermeasures(new NullSingleStation(), listCache, singleCache) == null, "Station cache returns null for null single CM");
            Check(TelemetryHelpers.ExtractStationCountermeasures(new EmptyStation(), listCache, singleCache) == null, "Station cache returns null for empty station");
            Check(TelemetryHelpers.ExtractStationCountermeasures(null, listCache, singleCache) == null, "Station cache guards null station");
            // Second hit exercises cache lookup path
            Check(TelemetryHelpers.ExtractStationCountermeasures(new SampleProperties(), listCache, singleCache) != null, "Station cache hit succeeds");
        }

        private static void TestSeekerAndCountermeasureClassifiers()
        {
            Check(TelemetryHelpers.ClassifySeekerRaw(null) == "Optical", "Null seeker -> Optical");
            Check(TelemetryHelpers.ClassifySeekerRaw("   ") == "Optical", "Blank seeker -> Optical");
            Check(TelemetryHelpers.ClassifySeekerRaw("Infrared") == "IR", "Infrared -> IR");
            Check(TelemetryHelpers.ClassifySeekerRaw("Short-Range IR Seeker") == "IR", "IR token -> IR");
            Check(TelemetryHelpers.ClassifySeekerRaw("AIRFRAME") == "Optical", "IR substring inside word is not IR");
            Check(TelemetryHelpers.ClassifySeekerRaw("SARH semi-active") == "SARH", "SARH -> SARH");
            Check(TelemetryHelpers.ClassifySeekerRaw("Anti-Radiation") == "ARAD", "Anti-Radiation -> ARAD");
            Check(TelemetryHelpers.ClassifySeekerRaw("ARM Seeker") == "ARAD", "ARM token -> ARAD");
            Check(TelemetryHelpers.ClassifySeekerRaw("ARMOR") == "Optical", "ARM substring inside word is not ARAD");
            Check(TelemetryHelpers.ClassifySeekerRaw("Active Radar ARH") == "ARH", "ARH -> ARH");
            Check(TelemetryHelpers.ClassifySeekerRaw("Laser Guided") == "Laser", "Laser -> Laser");
            Check(TelemetryHelpers.ClassifySeekerRaw("Optical TV") == "Optical", "Optical -> Optical");

            Check(!TelemetryHelpers.HasRadarSeeker(null), "HasRadarSeeker null");
            Check(!TelemetryHelpers.HasRadarSeeker(new List<string> { "IR", "Optical", "Laser" }), "HasRadarSeeker false for IR/Optical/Laser");
            Check(TelemetryHelpers.HasRadarSeeker(new List<string> { "IR", "ARH" }), "HasRadarSeeker true for ARH");
            Check(TelemetryHelpers.HasRadarSeeker(new List<string> { "SARH" }), "HasRadarSeeker true for SARH");
            Check(TelemetryHelpers.HasRadarSeeker(new List<string> { "ARAD" }), "HasRadarSeeker true for ARAD");

            Check(!TelemetryHelpers.HasToken("", "IR"), "HasToken empty text");
            Check(!TelemetryHelpers.HasToken("IR", ""), "HasToken empty token");

            MemberInfo dispMember = TelemetryHelpers.ResolveMember(typeof(FlareDisp), "displayName", null);
            Check(TelemetryHelpers.ClassifyCountermeasure(new FlareDisp(), dispMember) == "flares", "ClassifyCountermeasure flare");
            Check(TelemetryHelpers.ClassifyCountermeasure(new JammerPod(), TelemetryHelpers.ResolveMember(typeof(JammerPod), "displayName", null)) == "jammer", "ClassifyCountermeasure jammer");
            Check(TelemetryHelpers.ClassifyCountermeasure(new GenericUnit(), TelemetryHelpers.ResolveMember(typeof(GenericUnit), "displayName", null)) == "chaff", "ClassifyCountermeasure chaff");
            Check(TelemetryHelpers.ClassifyCountermeasure(new UnknownDisp(), TelemetryHelpers.ResolveMember(typeof(UnknownDisp), "displayName", null)) == string.Empty, "ClassifyCountermeasure unknown");
            Check(TelemetryHelpers.ClassifyCountermeasure(null, dispMember) == string.Empty, "ClassifyCountermeasure null");

            Check(Math.Abs(TelemetryHelpers.NormalizeAngle(-10f) - 350f) < 0.001f, "NormalizeAngle wraps negative");
            Check(Math.Abs(TelemetryHelpers.NormalizeAngle(375f) - 15f) < 0.001f, "NormalizeAngle wraps >= 360");
        }

        private static void TestAtomicJsonAndFormatting()
        {
            string tmpDir = Path.Combine(Path.GetTempPath(), "joker_telemetry_tests_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(tmpDir);
            try
            {
                string target = Path.Combine(tmpDir, "telemetry.json");
                TelemetryHelpers.WriteAtomicJson(target, "{\"v\":1}");
                byte[] bytes1 = File.ReadAllBytes(target);
                Check(bytes1.Length == 7 && bytes1[0] == (byte)'{', "WriteAtomicJson writes UTF-8 without BOM on create");
                Check(!File.Exists(target + ".tmp"), "WriteAtomicJson leaves no .tmp after create");

                TelemetryHelpers.WriteAtomicJson(target, "{\"v\":2}");
                byte[] bytes2 = File.ReadAllBytes(target);
                Check(Encoding.UTF8.GetString(bytes2) == "{\"v\":2}", "WriteAtomicJson atomically replaces existing file");
                Check(bytes2[0] == (byte)'{', "WriteAtomicJson keeps UTF-8 no-BOM on replace");
                Check(!File.Exists(target + ".tmp"), "WriteAtomicJson leaves no .tmp after replace");
            }
            finally
            {
                if (Directory.Exists(tmpDir))
                {
                    Directory.Delete(tmpDir, true);
                }
            }

            StringBuilder sb = new StringBuilder();
            sb.Append('{');
            TelemetryHelpers.AppendKeyString(sb, "msg", "a\"b\\c\n\r\t\x07", false);
            TelemetryHelpers.AppendKeyBool(sb, "ok", true, true);
            TelemetryHelpers.AppendKeyInt(sb, "cnt", 7, true);
            TelemetryHelpers.AppendKeyNullableInt(sb, "n1", 3, true);
            TelemetryHelpers.AppendKeyNullableInt(sb, "n2", null, true);
            TelemetryHelpers.AppendKeyNumber(sb, "d1", 12.346, true);
            TelemetryHelpers.AppendKeyNumber(sb, "d2", double.NaN, true);
            TelemetryHelpers.AppendKeyNullableNumber(sb, "f1", 45.67f, true);
            TelemetryHelpers.AppendKeyNullableNumber(sb, "f2", float.PositiveInfinity, true);
            TelemetryHelpers.AppendKeyNullableNumber(sb, "f3", null, true);
            TelemetryHelpers.AppendKeyStringArray(sb, "arr", new List<string> { "IR", "ARH" }, true);
            sb.Append('}');
            string expected = "{\"msg\":\"a\\\"b\\\\c\\n\\r\\t\\u0007\",\"ok\":true,\"cnt\":7,\"n1\":3,\"n2\":null,\"d1\":12.35,\"d2\":null,\"f1\":45.7,\"f2\":null,\"f3\":null,\"arr\":[\"IR\",\"ARH\"]}";
            Check(sb.ToString() == expected, "JSON formatting and escaping exact match");
        }

        private static void TestHudWireParsers()
        {
            Check(TelemetryHelpers.ParseHudStatusWire(null) == null, "ParseHudStatusWire null");
            Check(TelemetryHelpers.ParseHudStatusWire("onlyone") == null, "ParseHudStatusWire single line");
            Check(TelemetryHelpers.ParseHudStatusWire("ok\n   ") == null, "ParseHudStatusWire blank text");
            TelemetryHelpers.HudStatusData st = TelemetryHelpers.ParseHudStatusWire("listening\r\n● JOKER LISTENING");
            Check(st != null && st.Tone == "listening" && st.Text == "● JOKER LISTENING", "ParseHudStatusWire valid");
            TelemetryHelpers.HudStatusData stUnknown = TelemetryHelpers.ParseHudStatusWire("weird\nREADY");
            Check(stUnknown != null && stUnknown.Tone == "ok", "ParseHudStatusWire unknown tone falls back to ok");

            Check(TelemetryHelpers.ParseHudBannerWire(null) == null, "ParseHudBannerWire null");
            Check(TelemetryHelpers.ParseHudBannerWire("1\n5\nok\nJOKER") == null, "ParseHudBannerWire too few lines");
            Check(TelemetryHelpers.ParseHudBannerWire("\n5\nok\nJOKER\nHi") == null, "ParseHudBannerWire blank id");
            Check(TelemetryHelpers.ParseHudBannerWire("1\nbad\nok\nJOKER\nHi") == null, "ParseHudBannerWire non-int ttl");
            Check(TelemetryHelpers.ParseHudBannerWire("1\n18\nok\nJOKER\n   ") == null, "ParseHudBannerWire blank body when ttl>0");
            TelemetryHelpers.HudBannerData bdClear = TelemetryHelpers.ParseHudBannerWire("1-0\n0\nok\nJOKER\n");
            Check(bdClear != null && bdClear.TtlSeconds == 0, "ParseHudBannerWire ttl=0 clear");
            TelemetryHelpers.HudBannerData bd = TelemetryHelpers.ParseHudBannerWire("1-1\n18\nwarn\n\nSplash one bandit!");
            Check(bd != null && bd.Id == "1-1" && bd.TtlSeconds == 18 && bd.Tone == "warn" && bd.Title == "JOKER" && bd.Body == "Splash one bandit!", "ParseHudBannerWire valid");
            TelemetryHelpers.HudBannerData bdClamp = TelemetryHelpers.ParseHudBannerWire("1-2\n999\nthinking\nYOU\n" + new string('A', 600));
            Check(bdClamp != null && bdClamp.TtlSeconds == 120 && bdClamp.Body.Length == 480, "ParseHudBannerWire clamps ttl and body");
            TelemetryHelpers.HudBannerData bdNeg = TelemetryHelpers.ParseHudBannerWire("1-3\n-5\nerror\nERR\nDown");
            Check(bdNeg != null && bdNeg.TtlSeconds == 0 && bdNeg.Tone == "error", "ParseHudBannerWire negative ttl clamps to 0");
        }

        public static int Main()
        {
            TestResolveAndReadMember();
            TestCaches();
            TestSeekerAndCountermeasureClassifiers();
            TestAtomicJsonAndFormatting();
            TestHudWireParsers();
            Console.WriteLine($"JokerTelemetry.Tests: {_passed} passed, {_failed} failed.");
            return _failed == 0 ? 0 : 1;
        }
    }
}
