using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using TaleWorlds.Engine;
using TaleWorlds.Library;

namespace BLEditorBridge
{
    internal static class SceneEnv
    {
        private static float Num(JToken t, string name, bool clamp01)
        {
            if (t == null || (t.Type != JTokenType.Float && t.Type != JTokenType.Integer))
                throw new Exception(name + " must be a number");
            float v = (float)t;
            if (float.IsNaN(v) || float.IsInfinity(v)) throw new Exception(name + " must be a finite number");
            return clamp01 ? Math.Max(0f, Math.Min(1f, v)) : v;
        }

        private static Vec3 Rgb(JToken t, string name)
        {
            JArray arr = t as JArray;
            if (arr == null || arr.Count != 3) throw new Exception(name + " must be [r, g, b]");
            return new Vec3(Num(arr[0], name, false), Num(arr[1], name, false), Num(arr[2], name, false));
        }

        private static JToken Get(JObject a, string key)
        {
            JToken t = a[key];
            return t == null || t.Type == JTokenType.Null ? null : t;
        }

        public static JToken Apply(JObject a, Scene scene)
        {
            List<string> applied = new List<string>();
            JToken t;
            if ((t = Get(a, "atmosphere")) != null) { scene.SetAtmosphereWithName((string)t); applied.Add("atmosphere"); }
            if ((t = Get(a, "winter")) != null) { scene.SetWinterTimeFactor(Num(t, "winter", true)); applied.Add("winter"); }
            if ((t = Get(a, "forced_snow")) != null)
            {
                if (t.Type != JTokenType.Boolean) throw new Exception("forced_snow must be a boolean");
                scene.SetForcedSnow((bool)t); applied.Add("forced_snow");
            }
            if ((t = Get(a, "snow_density")) != null) { scene.SetSnowDensity(Num(t, "snow_density", true)); applied.Add("snow_density"); }
            if ((t = Get(a, "rain_density")) != null) { scene.SetRainDensity(Num(t, "rain_density", true)); applied.Add("rain_density"); }
            if ((t = Get(a, "fog")) != null)
            {
                JObject f = t as JObject;
                if (f == null) throw new Exception("fog must be an object {density, color, falloff}");
                Vec3 color = Rgb(f["color"], "fog.color");
                scene.SetFog(Num(f["density"], "fog.density", false), ref color, Num(f["falloff"], "fog.falloff", false));
                applied.Add("fog");
            }
            if ((t = Get(a, "fog_advanced")) != null)
            {
                JObject f = t as JObject;
                if (f == null) throw new Exception("fog_advanced must be an object {falloff_offset, min_fog, start_dist}");
                scene.SetFogAdvanced(Num(f["falloff_offset"], "fog_advanced.falloff_offset", false),
                    Num(f["min_fog"], "fog_advanced.min_fog", false), Num(f["start_dist"], "fog_advanced.start_dist", false));
                applied.Add("fog_advanced");
            }
            if ((t = Get(a, "fog_ambient")) != null) { Vec3 c = Rgb(t, "fog_ambient"); scene.SetFogAmbientColor(ref c); applied.Add("fog_ambient"); }
            if ((t = Get(a, "sky_brightness")) != null) { scene.SetSkyBrightness(Num(t, "sky_brightness", false)); applied.Add("sky_brightness"); }
            if ((t = Get(a, "color_grade")) != null) { scene.SetSceneColorGrade((string)t); applied.Add("color_grade"); }

            JObject o = new JObject();
            o["applied"] = new JArray(applied);
            o["winter"] = scene.GetWinterTimeFactor();
            o["fog_density"] = scene.GetFog();
            o["rain_density"] = scene.GetRainDensity();
            o["snow_density"] = scene.GetSnowDensity();
            o["color_grade_index"] = scene.GetSceneColorGradeIndex();
            if (applied.Count > 0) BridgeLog.Write("scene_env applied: " + string.Join(", ", applied));
            return o;
        }
    }
}
