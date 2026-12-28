// SPDX-License-Identifier: GPL-3.0-or-later
// Pure reflection, caching, classification, atomic I/O, and JSON serialization helpers
// shared by JokerTelemetryPlugin (netstandard2.1) and JokerTelemetry.Tests (net8.0).

using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;

namespace JokerTelemetry
{
    public static class TelemetryHelpers
    {
        public const BindingFlags AnyMember =
            BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static;

        public static readonly UTF8Encoding Utf8NoBom = new UTF8Encoding(false);

        private static bool DefaultIsAlive(object obj)
        {
            return !ReferenceEquals(obj, null);
        }

        public static MemberInfo ResolveMember(Type type, string name, List<string> missing)
        {
            if (type == null || string.IsNullOrEmpty(name))
            {
                return null;
            }
            MemberInfo member = (MemberInfo)type.GetField(name, AnyMember)
                ?? type.GetProperty(name, AnyMember);
            if (member == null && missing != null)
            {
                missing.Add(type.Name + "." + name);
            }
            return member;
        }

        public static object ReadMemberValue(
            MemberInfo member,
            object target,
            Func<object, bool> isAlive = null)
        {
            Func<object, bool> aliveCheck = isAlive ?? DefaultIsAlive;
            if (member == null || !aliveCheck(target))
            {
                return null;
            }
            if (member is FieldInfo fi)
            {
                return fi.GetValue(target);
            }
            if (member is PropertyInfo pi)
            {
                return pi.GetValue(target, null);
            }
            return null;
        }

        public static string ReadCachedMissionName(
            object mission,
            Dictionary<Type, MemberInfo> cache,
            Func<object, bool> isAlive = null)
        {
            Func<object, bool> aliveCheck = isAlive ?? DefaultIsAlive;
            if (!aliveCheck(mission))
            {
                return "singleplayer";
            }
            Type mType = mission.GetType();
            if (!cache.TryGetValue(mType, out MemberInfo nameMember))
            {
                nameMember = ResolveMember(mType, "Name", null);
                cache[mType] = nameMember;
            }
            string title = ReadMemberValue(nameMember, mission, aliveCheck) as string;
            return !string.IsNullOrWhiteSpace(title) ? title.Trim() : "singleplayer";
        }

        public static IEnumerable ExtractStationCountermeasures(
            object station,
            Dictionary<Type, MemberInfo> listCache,
            Dictionary<Type, MemberInfo> singleCache,
            Func<object, bool> isAlive = null)
        {
            Func<object, bool> aliveCheck = isAlive ?? DefaultIsAlive;
            if (!aliveCheck(station))
            {
                return null;
            }
            Type stType = station.GetType();
            if (!listCache.TryGetValue(stType, out MemberInfo listMember))
            {
                listMember = ResolveMember(stType, "countermeasures", null);
                listCache[stType] = listMember;
            }
            if (listMember != null)
            {
                return ReadMemberValue(listMember, station, aliveCheck) as IEnumerable;
            }
            if (!singleCache.TryGetValue(stType, out MemberInfo singleMember))
            {
                singleMember = ResolveMember(stType, "countermeasure", null);
                singleCache[stType] = singleMember;
            }
            if (singleMember != null)
            {
                object single = ReadMemberValue(singleMember, station, aliveCheck);
                return aliveCheck(single) ? new[] { single } : null;
            }
            return null;
        }

        public sealed class HudBannerData
        {
            public string Id = string.Empty;
            public int TtlSeconds;
            public string Tone = "ok";
            public string Title = "JOKER";
            public string Body = string.Empty;
        }

        public sealed class HudStatusData
        {
            public string Tone = "ok";
            public string Text = string.Empty;
        }

        private static string NormalizeHudTone(string raw)
        {
            string t = (raw ?? string.Empty).Trim().ToLowerInvariant();
            switch (t)
            {
                case "listening":
                case "thinking":
                case "ok":
                case "warn":
                case "error":
                    return t;
                default:
                    return "ok";
            }
        }

        public static HudBannerData ParseHudBannerWire(string wire)
        {
            if (string.IsNullOrWhiteSpace(wire))
            {
                return null;
            }
            string[] lines = wire.Replace("\r\n", "\n").Split(new[] { '\n' }, 5);
            if (lines.Length < 5)
            {
                return null;
            }
            string id = lines[0].Trim();
            if (string.IsNullOrEmpty(id))
            {
                return null;
            }
            if (!int.TryParse(lines[1].Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out int ttl))
            {
                return null;
            }
            ttl = Math.Max(0, Math.Min(120, ttl));
            string title = lines[3].Trim();
            string body = lines[4].Trim();
            if (ttl > 0 && string.IsNullOrEmpty(body))
            {
                return null;
            }
            return new HudBannerData
            {
                Id = id,
                TtlSeconds = ttl,
                Tone = NormalizeHudTone(lines[2]),
                Title = string.IsNullOrEmpty(title) ? "JOKER" : title,
                Body = body.Length > 480 ? body.Substring(0, 480) : body,
            };
        }

        public static HudStatusData ParseHudStatusWire(string wire)
        {
            if (string.IsNullOrWhiteSpace(wire))
            {
                return null;
            }
            string[] lines = wire.Replace("\r\n", "\n").Split(new[] { '\n' }, 2);
            if (lines.Length < 2 || string.IsNullOrWhiteSpace(lines[1]))
            {
                return null;
            }
            string text = lines[1].Trim();
            return new HudStatusData
            {
                Tone = NormalizeHudTone(lines[0]),
                Text = text.Length > 120 ? text.Substring(0, 120) : text,
            };
        }

        public static bool HasRadarSeeker(List<string> seekers)
        {
            if (seekers == null)
            {
                return false;
            }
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

        public static string ClassifySeekerRaw(string raw)
        {
            if (string.IsNullOrWhiteSpace(raw))
            {
                return "Optical";
            }
            string upper = raw.Trim().ToUpperInvariant();
            if (upper.Contains("INFRARED") || HasToken(upper, "IR"))
            {
                return "IR";
            }
            if (upper.Contains("SARH"))
            {
                return "SARH";
            }
            if (upper.Contains("ARAD")
                || upper.Contains("ANTI-RADIATION")
                || upper.Contains("ANTIRADIATION")
                || HasToken(upper, "ARM"))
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

        public static bool HasToken(string text, string token)
        {
            if (string.IsNullOrEmpty(text) || string.IsNullOrEmpty(token))
            {
                return false;
            }
            int idx = 0;
            while ((idx = text.IndexOf(token, idx, StringComparison.Ordinal)) >= 0)
            {
                bool leftOk = idx == 0 || !char.IsLetterOrDigit(text[idx - 1]);
                int end = idx + token.Length;
                bool rightOk = end >= text.Length || !char.IsLetterOrDigit(text[end]);
                if (leftOk && rightOk)
                {
                    return true;
                }
                idx = end;
            }
            return false;
        }

        public static string ClassifyCountermeasure(
            object cm,
            MemberInfo displayNameMember,
            Func<object, bool> isAlive = null)
        {
            Func<object, bool> aliveCheck = isAlive ?? DefaultIsAlive;
            if (!aliveCheck(cm))
            {
                return string.Empty;
            }
            string typeName = cm.GetType().Name.ToLowerInvariant();
            string display = ((ReadMemberValue(displayNameMember, cm, aliveCheck) as string) ?? string.Empty)
                .ToLowerInvariant();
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

        public static float ReadFloat(MemberInfo member, object target, Func<object, bool> isAlive = null)
        {
            object val = ReadMemberValue(member, target, isAlive);
            if (val is float f && !float.IsNaN(f) && !float.IsInfinity(f))
            {
                return f;
            }
            return 0f;
        }

        public static int ReadInt(MemberInfo member, object target, Func<object, bool> isAlive = null)
        {
            object val = ReadMemberValue(member, target, isAlive);
            return val is int i ? i : 0;
        }

        public static bool ReadBool(MemberInfo member, object target, Func<object, bool> isAlive = null)
        {
            object val = ReadMemberValue(member, target, isAlive);
            return val is bool b && b;
        }

        public static float NormalizeAngle(float deg)
        {
            float mod = deg % 360f;
            return mod < 0f ? mod + 360f : mod;
        }

        public static void WriteAtomicJson(string path, string json)
        {
            string tmpPath = path + ".tmp";
            try
            {
                File.WriteAllText(tmpPath, json, Utf8NoBom);
                if (File.Exists(path))
                {
                    IOException lastErr = null;
                    for (int attempt = 0; attempt < 3; attempt++)
                    {
                        try
                        {
                            File.Replace(tmpPath, path, null, true);
                            return;
                        }
                        catch (IOException ex)
                        {
                            lastErr = ex;
                            System.Threading.Thread.Sleep(5);
                        }
                    }
                    throw lastErr;
                }
                else
                {
                    File.Move(tmpPath, path);
                }
            }
            catch
            {
                try
                {
                    if (File.Exists(tmpPath))
                    {
                        File.Delete(tmpPath);
                    }
                }
                catch
                {
                    // Ignore cleanup errors on failed write.
                }
                throw;
            }
        }

        public static void AppendKey(StringBuilder sb, string key, bool comma)
        {
            if (comma)
            {
                sb.Append(',');
            }
            sb.Append('"').Append(key).Append("\":");
        }

        public static void AppendKeyString(StringBuilder sb, string key, string value, bool comma)
        {
            AppendKey(sb, key, comma);
            AppendEscapedString(sb, value ?? string.Empty);
        }

        public static void AppendKeyBool(StringBuilder sb, string key, bool value, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append(value ? "true" : "false");
        }

        public static void AppendKeyInt(StringBuilder sb, string key, int value, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append(value.ToString(CultureInfo.InvariantCulture));
        }

        public static void AppendKeyNullableInt(StringBuilder sb, string key, int? value, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append(value.HasValue ? value.Value.ToString(CultureInfo.InvariantCulture) : "null");
        }

        public static void AppendKeyNumber(StringBuilder sb, string key, double value, bool comma)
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

        public static void AppendKeyNullableNumber(StringBuilder sb, string key, float? value, bool comma)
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

        public static void AppendKeyStringArray(StringBuilder sb, string key, List<string> values, bool comma)
        {
            AppendKey(sb, key, comma);
            sb.Append('[');
            if (values != null)
            {
                for (int i = 0; i < values.Count; i++)
                {
                    if (i > 0)
                    {
                        sb.Append(',');
                    }
                    AppendEscapedString(sb, values[i] ?? string.Empty);
                }
            }
            sb.Append(']');
        }

        public static void AppendEscapedString(StringBuilder sb, string text)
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
