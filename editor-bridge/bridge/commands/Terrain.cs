using System;
using System.Collections.Generic;
using System.Diagnostics;
using Newtonsoft.Json.Linq;
using TaleWorlds.Engine;

namespace BLEditorBridge
{
    // Replaces the terrain of the live editor scene (heights + layers). Recipe from vanilla ProceduralTerrainTestScript.
    internal static class Terrain
    {
        private class Hill { public float X, Y, R, H; }

        private class LayerSpec
        {
            public string Material, Physics, Mode = "all";
            public string[] Textures = new string[4];   // diffuse, normal, specular, displacement
            public float? UvScale, Parallax, MaxSlope;
            public float Value = 1f, From, To, Scale = 0.01f, Seed;
            public int Index;
        }

        private static JToken Opt(JObject o, string key)
        {
            JToken t = o[key];
            return t == null || t.Type == JTokenType.Null ? null : t;
        }

        private static float Num(JToken t, string name)
        {
            if (t == null || (t.Type != JTokenType.Float && t.Type != JTokenType.Integer))
                throw new Exception(name + " must be a number");
            float v = (float)t;
            if (float.IsNaN(v) || float.IsInfinity(v)) throw new Exception(name + " must be finite");
            return v;
        }

        private static float NumOr(JObject o, string key, float def, string name)
        {
            JToken t = Opt(o, key);
            return t == null ? def : Num(t, name);
        }

        private static float InRange(float v, float lo, float hi, string name)
        {
            if (v < lo || v > hi) throw new Exception(name + " must be in " + lo + ".." + hi);
            return v;
        }

        private static string Str(JToken t, string name)
        {
            if (t == null || t.Type != JTokenType.String || string.IsNullOrEmpty((string)t)) throw new Exception(name + " must be a non-empty string");
            return (string)t;
        }

        public static JToken Generate(JObject a, Scene scene)
        {
            Stopwatch sw = Stopwatch.StartNew();
            try
            {
                int nx = 4, ny = 4;
                JToken nd = Opt(a, "node_dim");
                if (nd != null)
                {
                    JArray arr = nd as JArray;
                    if (arr == null || arr.Count != 2) throw new Exception("node_dim must be [nx, ny]");
                    nx = (int)InRange(Num(arr[0], "node_dim[0]"), 1, 16, "node_dim[0]");
                    ny = (int)InRange(Num(arr[1], "node_dim[1]"), 1, 16, "node_dim[1]");
                }
                float nodeSize = InRange(NumOr(a, "node_size", 100f, "node_size"), 10f, 500f, "node_size");
                int detail = (int)InRange(NumOr(a, "detail", 7f, "detail"), 4f, 8f, "detail");
                float minH = NumOr(a, "min_height", -5f, "min_height");
                float maxH = NumOr(a, "max_height", 60f, "max_height");
                if (maxH <= minH) throw new Exception("max_height must be greater than min_height");
                JToken bl = Opt(a, "base_layer");
                string baseLayer = bl == null ? "desert_a" : Str(bl, "base_layer");

                float hBase = 0f, noiseAmp = 0f, noiseFreq = 0.05f;
                List<Hill> hills = new List<Hill>();
                JToken ht = Opt(a, "height");
                if (ht != null)
                {
                    JObject ho = ht as JObject;
                    if (ho == null) throw new Exception("height must be an object");
                    hBase = NumOr(ho, "base", 0f, "height.base");
                    noiseAmp = NumOr(ho, "noise_amp", 0f, "height.noise_amp");
                    noiseFreq = NumOr(ho, "noise_freq", 0.05f, "height.noise_freq");
                    JToken hl = Opt(ho, "hills");
                    if (hl != null)
                    {
                        JArray ha = hl as JArray;
                        if (ha == null) throw new Exception("height.hills must be a list");
                        foreach (JToken h in ha)
                        {
                            JObject hobj = h as JObject;
                            JArray c = hobj == null ? null : hobj["center"] as JArray;
                            if (c == null || c.Count != 2) throw new Exception("each hill needs center [x, y], radius, height");
                            float r = Num(hobj["radius"], "hill.radius");
                            if (r <= 0f) throw new Exception("hill.radius must be > 0");
                            hills.Add(new Hill { X = Num(c[0], "hill.center[0]"), Y = Num(c[1], "hill.center[1]"), R = r, H = Num(hobj["height"], "hill.height") });
                        }
                    }
                }

                List<LayerSpec> layers = new List<LayerSpec>();
                JToken lt = Opt(a, "layers");
                if (lt != null)
                {
                    JArray la = lt as JArray;
                    if (la == null) throw new Exception("layers must be a list");
                    foreach (JToken l in la) layers.Add(ParseLayer(l as JObject));
                }

                BridgeLog.Write("terrain_generate start " + nx + "x" + ny + " nodes, size " + nodeSize + ", detail " + detail + ", layers " + layers.Count);

                int verts = (1 << detail) + 1;
                float quadLen = nodeSize / (verts - 1);
                float[] heights = new float[verts * verts];
                float[] weights = new float[verts * verts];
                TerrainEditContext ctx = new TerrainEditContext(scene, nx, ny, nodeSize, minH, maxH, detail, baseLayer);
                for (int i = 0; i < nx; i++)
                    for (int j = 0; j < ny; j++)
                    {
                        FillHeights(heights, i, j, verts, quadLen, nodeSize, hBase, noiseAmp, noiseFreq, hills, minH, maxH);
                        ctx.SetHeightData(i, j, heights);
                    }

                foreach (LayerSpec ls in layers)
                {
                    int idx = ctx.AddLayerFromMaterial(ls.Material);
                    ls.Index = idx;
                    if (ls.Textures[0] != null) ctx.SetLayerTexture(idx, TerrainEditContext.TextureSlot.Diffuse, ls.Textures[0]);
                    if (ls.Textures[1] != null) ctx.SetLayerTexture(idx, TerrainEditContext.TextureSlot.NormalMap, ls.Textures[1]);
                    if (ls.Textures[2] != null) ctx.SetLayerTexture(idx, TerrainEditContext.TextureSlot.SpecularMap, ls.Textures[2]);
                    if (ls.Textures[3] != null) ctx.SetLayerTexture(idx, TerrainEditContext.TextureSlot.DisplacementMap, ls.Textures[3]);
                    if (ls.Physics != null) ctx.SetLayerProperty(idx, TerrainEditContext.LayerProperty.PhysicsMaterial, ls.Physics);
                    if (ls.UvScale.HasValue)
                    {
                        ctx.SetLayerProperty(idx, TerrainEditContext.LayerProperty.UvScaleX, ls.UvScale.Value);
                        ctx.SetLayerProperty(idx, TerrainEditContext.LayerProperty.UvScaleY, ls.UvScale.Value);
                    }
                    if (ls.Parallax.HasValue)
                    {
                        ctx.SetLayerProperty(idx, TerrainEditContext.LayerProperty.ParallaxAmount, ls.Parallax.Value);
                        if (ls.Parallax.Value > 0f) ctx.SetLayerProperty(idx, TerrainEditContext.LayerProperty.FlagUseParallax, 1f);
                    }
                }

                if (layers.Count > 0)
                {
                    for (int i = 0; i < nx; i++)
                        for (int j = 0; j < ny; j++)
                        {
                            FillHeights(heights, i, j, verts, quadLen, nodeSize, hBase, noiseAmp, noiseFreq, hills, minH, maxH);
                            foreach (LayerSpec ls in layers)
                            {
                                FillWeights(weights, heights, ls, verts, quadLen, i * nodeSize, j * nodeSize);
                                ctx.SetLayerWeightData(i, j, ls.Index, weights);
                            }
                        }
                }
                // No flora is added, so FinalizeFlora is not called (vanilla calls it only after AddProceduralFlora/AddPlacedFlora).
                ctx.FinalizeEditing();

                JObject res = new JObject();
                res["nodes"] = new JArray(nx, ny);
                res["size_m"] = new JArray(nx * nodeSize, ny * nodeSize);
                res["verts_per_node"] = verts;
                JArray lres = new JArray();
                foreach (LayerSpec ls in layers) lres.Add(new JObject { { "material", ls.Material }, { "index", ls.Index } });
                res["layers"] = lres;
                res["ms"] = sw.ElapsedMilliseconds;
                BridgeLog.Write("terrain_generate done in " + sw.ElapsedMilliseconds + " ms");
                return res;
            }
            catch (Exception e)
            {
                BridgeLog.Write("terrain_generate failed: " + e.GetType().Name + ": " + e.Message);
                throw new Exception("terrain_generate failed: " + e.Message);
            }
        }

        private static LayerSpec ParseLayer(JObject l)
        {
            if (l == null) throw new Exception("each layer must be an object");
            LayerSpec s = new LayerSpec();
            s.Material = Str(l["material"], "layer.material");
            JToken tx = Opt(l, "textures");
            if (tx != null)
            {
                JObject to = tx as JObject;
                if (to == null) throw new Exception("layer.textures must be an object");
                string[] keys = { "diffuse", "normal", "specular", "displacement" };
                for (int k = 0; k < 4; k++)
                    if (Opt(to, keys[k]) != null) s.Textures[k] = Str(to[keys[k]], "textures." + keys[k]);
            }
            if (Opt(l, "physics") != null) s.Physics = Str(l["physics"], "layer.physics");
            if (Opt(l, "uv_scale") != null) s.UvScale = Num(l["uv_scale"], "layer.uv_scale");
            if (Opt(l, "parallax") != null) s.Parallax = Num(l["parallax"], "layer.parallax");
            if (Opt(l, "max_slope") != null) s.MaxSlope = Num(l["max_slope"], "layer.max_slope");
            JToken w = Opt(l, "weight");
            if (w != null)
            {
                JObject wo = w as JObject;
                if (wo == null) throw new Exception("layer.weight must be an object");
                s.Mode = Str(wo["mode"], "weight.mode");
                if (s.Mode == "all") s.Value = NumOr(wo, "value", 1f, "weight.value");
                else if (s.Mode == "slope")
                {
                    s.From = Num(wo["from"], "weight.from"); s.To = Num(wo["to"], "weight.to");
                }
                else if (s.Mode == "noise")
                {
                    s.Scale = Num(wo["scale"], "weight.scale"); s.From = Num(wo["from"], "weight.from");
                    s.To = Num(wo["to"], "weight.to"); s.Seed = NumOr(wo, "seed", 0f, "weight.seed");
                }
                else throw new Exception("weight.mode must be all, slope or noise");
            }
            return s;
        }

        private static void FillHeights(float[] heights, int nx, int ny, int verts, float quadLen, float nodeSize,
            float hBase, float noiseAmp, float noiseFreq, List<Hill> hills, float minH, float maxH)
        {
            float ox = nx * nodeSize, oy = ny * nodeSize;
            for (int i = 0; i < verts; i++)
                for (int j = 0; j < verts; j++)
                {
                    float x = ox + i * quadLen, y = oy + j * quadLen;
                    float h = hBase;
                    if (noiseAmp != 0f) h += FbmNoise(x * noiseFreq, y * noiseFreq, 3) * noiseAmp;
                    foreach (Hill hill in hills)
                    {
                        float dx = x - hill.X, dy = y - hill.Y;
                        float d2 = (dx * dx + dy * dy) / (hill.R * hill.R);
                        h += (float)Math.Exp(-d2) * hill.H;
                    }
                    heights[i * verts + j] = Math.Max(minH, Math.Min(maxH, h));
                }
        }

        private static void FillWeights(float[] w, float[] heights, LayerSpec s, int verts, float quadLen, float nodeX, float nodeY)
        {
            for (int i = 0; i < verts; i++)
                for (int j = 0; j < verts; j++)
                {
                    int n = i * verts + j;
                    float dx = (heights[Math.Min(i + 1, verts - 1) * verts + j] - heights[Math.Max(i - 1, 0) * verts + j]) / (2f * quadLen);
                    float dy = (heights[i * verts + Math.Min(j + 1, verts - 1)] - heights[i * verts + Math.Max(j - 1, 0)]) / (2f * quadLen);
                    float slope = (float)Math.Sqrt(dx * dx + dy * dy);
                    float v;
                    if (s.Mode == "slope") v = SmoothStep(s.From, s.To, slope);
                    else if (s.Mode == "noise")
                    {
                        float x = nodeX + i * quadLen, y = nodeY + j * quadLen;
                        v = SmoothStep(s.From, s.To, FbmNoise(x * s.Scale + s.Seed, y * s.Scale + s.Seed, 3) * 0.5f + 0.5f);
                    }
                    else v = s.Value;
                    if (s.MaxSlope.HasValue) v *= 1f - SmoothStep(s.MaxSlope.Value * 0.8f, s.MaxSlope.Value, slope);
                    w[n] = v;
                }
        }

        private static float SmoothStep(float e0, float e1, float x)
        {
            if (e1 <= e0) return x < e0 ? 0f : 1f;
            float t = (x - e0) / (e1 - e0);
            t = t < 0f ? 0f : (t > 1f ? 1f : t);
            return t * t * (3f - 2f * t);
        }

        private static float FbmNoise(float x, float y, int octaves)
        {
            float sum = 0f, amp = 0.5f, freq = 1f;
            for (int i = 0; i < octaves; i++)
            {
                sum += ValueNoise(x * freq, y * freq) * amp;
                freq *= 2f; amp *= 0.5f;
            }
            return sum;
        }

        private static float ValueNoise(float x, float y)
        {
            int xi = (int)Math.Floor(x), yi = (int)Math.Floor(y);
            float fx = x - xi, fy = y - yi;
            float sx = fx * fx * (3f - 2f * fx), sy = fy * fy * (3f - 2f * fy);
            float a = PseudoRandom(xi, yi), b = PseudoRandom(xi + 1, yi);
            float c = PseudoRandom(xi, yi + 1), d = PseudoRandom(xi + 1, yi + 1);
            float top = a + (b - a) * sx, bot = c + (d - c) * sx;
            return top + (bot - top) * sy;
        }

        private static float PseudoRandom(int x, int y)
        {
            int n = unchecked(x * 1619 + y * 31337 + 6971);
            int m = unchecked((n ^ (int)((uint)n >> 16)) * 73244475);
            return (float)(uint)((m ^ (int)((uint)m >> 16)) & 0xFFFF) / 32767.5f - 1f;
        }
    }
}
