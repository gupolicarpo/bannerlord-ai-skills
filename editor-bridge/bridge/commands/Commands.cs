using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using TaleWorlds.Engine;
using TaleWorlds.Library;
using TaleWorlds.MountAndBlade;

namespace BLEditorBridge
{
    internal static class Commands
    {
        private const float Rad2Deg = 180f / (float)Math.PI;
        private const float Deg2Rad = (float)Math.PI / 180f;

        public static JToken Execute(string cmd, JObject a, Scene scene, PendingCommand p)
        {
            if (cmd == null) throw new Exception("unknown command: " + cmd);
            if (scene == null) throw new Exception("no editor scene is open");
            switch (cmd)
            {
                case "list_entities": return ListEntities(a, scene);
                case "spawn_prefab": return SpawnPrefab(a, scene);
                case "set_transform": return SetTransform(a, scene);
                case "delete_entities": return Delete(a, scene);
                case "select_entities": return Select(a, scene);
                case "get_selection":
                {
                    List<GameEntity> sel = new List<GameEntity>();
                    Utilities.GetSelectedEntities(ref sel);
                    return new JArray(sel.Select(Entity));
                }
                case "get_camera":
                {
                    MatrixFrame f = scene.LastFinalRenderCameraFrame;
                    JObject o = new JObject();
                    o["position"] = Vec(f.origin);
                    o["s"] = Vec(f.rotation.s);
                    o["f"] = Vec(f.rotation.f);
                    o["u"] = Vec(f.rotation.u);
                    return o;
                }
                case "terrain_height":
                {
                    float h; Vec3 n;
                    scene.GetTerrainHeightAndNormal(new Vec2((float)a["x"], (float)a["y"]), out h, out n);
                    JObject o = new JObject();
                    o["height"] = h;
                    o["normal"] = Vec(n);
                    return o;
                }
                case "raycast": return Raycast(a, scene);
                case "render_view":
                    return RenderJob.Start(a, scene, p);
                case "terrain_generate":
                    return Terrain.Generate(a, scene);
                case "scene_env":
                    return SceneEnv.Apply(a, scene);
                case "camera_move":
                    MBEditor.ApplyDeltaToEditorCamera(ToVec(a["delta"]));
                    return new JObject();
                case "focus_camera":
                    MBEditor.ZoomToPosition(ToVec((JToken)a["position"]));
                    return new JObject();
                case "screenshot":
                {
                    string path = (string)a["path"];
                    string dir = System.IO.Path.GetDirectoryName(path);
                    if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                    if ((string)a["format"] == "native") Utilities.TakeScreenshot(path);
                    else Utilities.TakeScreenshotAsPng(path);
                    JObject o = new JObject();
                    o["path"] = path;
                    return o;
                }
                case "console":
                {
                    JObject o = new JObject();
                    o["output"] = Utilities.ExecuteCommandLineCommand((string)a["command"]);
                    return o;
                }
                default:
                    throw new Exception("unknown command: " + cmd);
            }
        }

        // ---- helpers ----
        private static JArray Vec(Vec3 v) { return new JArray((double)v.x, (double)v.y, (double)v.z); }

        private static Vec3 ToVec(JToken t)
        {
            JArray arr = t as JArray;
            if (arr == null || arr.Count != 3) throw new Exception("expected [x, y, z]");
            return new Vec3((float)arr[0], (float)arr[1], (float)arr[2]);
        }

        private static string IdOf(GameEntity e)
        {
            // GetGuid() on an entity without a GUID fires a native assert (entity->is_guid_valid()) in the Kit console.
            string g = e.IsGuidValid() ? e.GetGuid() : null;
            return !string.IsNullOrEmpty(g) ? g : "ptr:" + e.Pointer.ToUInt64().ToString("X");
        }

        private static JObject Entity(GameEntity e)
        {
            MatrixFrame f = e.GetGlobalFrame();
            Vec3 euler = f.rotation.GetEulerAngles();
            string prefab = e.GetPrefabName();
            JObject o = new JObject();
            o["id"] = IdOf(e);
            o["name"] = e.Name;
            o["tags"] = new JArray(e.Tags.Where(t => !string.IsNullOrEmpty(t)));
            o["position"] = Vec(f.origin);
            o["rotation_deg"] = new JArray(euler.x * Rad2Deg, euler.y * Rad2Deg, euler.z * Rad2Deg);
            o["scale"] = Vec(f.rotation.GetScaleVector());
            o["prefab"] = string.IsNullOrEmpty(prefab) ? null : prefab;
            return o;
        }

        private static GameEntity Resolve(string id, Scene scene)
        {
            GameEntity found = null;
            if (id != null && id.StartsWith("ptr:"))
            {
                ulong ptr;
                if (ulong.TryParse(id.Substring(4), System.Globalization.NumberStyles.HexNumber, null, out ptr))
                {
                    List<GameEntity> all = new List<GameEntity>();
                    scene.GetEntities(ref all);
                    found = all.FirstOrDefault(e => e.Pointer.ToUInt64() == ptr);
                }
            }
            else if (!string.IsNullOrEmpty(id))
            {
                found = scene.GetEntityWithGuid(id);
            }
            if (found == null) throw new Exception("entity not found: " + id);
            return found;
        }

        private static JToken ListEntities(JObject a, Scene scene)
        {
            string name = a["name_contains"] != null && a["name_contains"].Type != JTokenType.Null ? (string)a["name_contains"] : null;
            string tag = a["tag"] != null && a["tag"].Type != JTokenType.Null ? (string)a["tag"] : null;
            int limit = a["limit"] != null ? (int)a["limit"] : 100;
            List<GameEntity> all = new List<GameEntity>();
            scene.GetEntities(ref all);
            JArray res = new JArray();
            foreach (GameEntity e in all)
            {
                if (name != null && (e.Name ?? "").IndexOf(name, StringComparison.OrdinalIgnoreCase) < 0) continue;
                if (tag != null && !e.HasTag(tag)) continue;
                res.Add(Entity(e));
                if (res.Count >= limit) break;
            }
            return res;
        }

        private static JToken SpawnPrefab(JObject a, Scene scene)
        {
            string prefab = (string)a["prefab"];
            MatrixFrame frame = MatrixFrame.Identity;
            float yaw = a["yaw_deg"] != null ? (float)a["yaw_deg"] : 0f;
            frame.rotation.RotateAboutUp(yaw * Deg2Rad);
            frame.origin = ToVec(a["position"]);
            GameEntity e = GameEntity.Instantiate(scene, prefab, frame, true);
            if (e == null) throw new Exception("prefab not found or failed to instantiate: " + prefab);
            if (a["name"] != null && a["name"].Type != JTokenType.Null) e.Name = (string)a["name"];
            e.AddTag("mcp_spawned");
            return Entity(e);
        }

        private static JToken SetTransform(JObject a, Scene scene)
        {
            GameEntity e = Resolve((string)a["id"], scene);
            MatrixFrame frame = e.GetGlobalFrame();
            Vec3 oldScale = frame.rotation.GetScaleVector();
            bool hasPos = a["position"] != null && a["position"].Type != JTokenType.Null;
            bool hasRot = a["rotation_deg"] != null && a["rotation_deg"].Type != JTokenType.Null;
            bool hasScale = a["scale"] != null && a["scale"].Type != JTokenType.Null;
            if (hasPos) frame.origin = ToVec(a["position"]);
            if (hasRot)
            {
                Vec3 d = ToVec(a["rotation_deg"]);
                Mat3 rot = Mat3.Identity;
                Vec3 rad = new Vec3(d.x * Deg2Rad, d.y * Deg2Rad, d.z * Deg2Rad);
                rot.ApplyEulerAngles(in rad);
                if (hasScale) rot.ApplyScaleLocal((float)a["scale"]);
                else rot.ApplyScaleLocal(in oldScale);
                frame.rotation = rot;
            }
            else if (hasScale)
            {
                Mat3 rot = frame.rotation;
                rot.MakeUnit();
                rot.ApplyScaleLocal((float)a["scale"]);
                frame.rotation = rot;
            }
            e.SetGlobalFrame(in frame, true);
            return Entity(e);
        }

        private static JToken Delete(JObject a, Scene scene)
        {
            List<GameEntity> list = new List<GameEntity>();
            JArray missing = new JArray();
            foreach (JToken t in (JArray)a["ids"])
            {
                try { list.Add(Resolve((string)t, scene)); } catch (Exception) { missing.Add((string)t); }
            }
            if (list.Count > 0) Utilities.DeleteEntitiesInEditorScene(list);
            JObject o = new JObject();
            o["deleted"] = list.Count;
            o["not_found"] = missing;
            return o;
        }

        private static JToken Select(JObject a, Scene scene)
        {
            List<GameEntity> list = new List<GameEntity>();
            foreach (JToken t in (JArray)a["ids"])
            {
                try { list.Add(Resolve((string)t, scene)); } catch (Exception) { }
            }
            Utilities.SelectEntities(list);
            JObject o = new JObject();
            o["selected"] = list.Count;
            return o;
        }

        private static JToken Raycast(JObject a, Scene scene)
        {
            float dist; Vec3 point; WeakGameEntity weak;
            bool hit = scene.RayCastForClosestEntityOrTerrain(ToVec(a["start"]), ToVec(a["end"]), out dist, out point, out weak);
            JObject o = new JObject();
            o["hit"] = hit;
            o["distance"] = dist;
            o["point"] = hit ? Vec(point) : null;
            o["entity"] = hit && weak.IsValid ? Entity(GameEntity.CreateFromWeakEntity(weak)) : null;
            return o;
        }
    }
}

namespace BLEditorBridge
{
    public class BridgeHandler : IBridgeHandler
    {
        public string Version { get { return "1.0.1"; } }
        public bool Busy { get { return RenderJob.Active; } }
        public void Tick(Scene scene) { RenderJob.Tick(scene); }
        public JToken Execute(string cmd, JObject args, Scene scene, PendingCommand p)
        {
            return Commands.Execute(cmd, args, scene, p);
        }
    }
}
