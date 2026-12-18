using System;
using System.IO;
using Newtonsoft.Json.Linq;
using TaleWorlds.Engine;
using TaleWorlds.Library;

namespace BLEditorBridge
{
    // Offscreen render of the editor scene from an arbitrary camera. One job at a time; replies are deferred.
    internal static class RenderJob
    {
        public static bool Active { get { return _active; } }

        private static SceneView _view;
        private static Texture _tex;
        private static Camera _cam;
        private static PendingCommand _p;
        private static UIntPtr _scenePtr;
        private static string _path;
        private static int _w, _h;
        private static int _phase;          // 0 wait ready, 1 wait texture file, 2 wait view file
        private static int _frames, _ready, _phaseFrames, _lastFrameNo;
        private static long _lastSize;
        private static DateTime _startedUtc;
        private static bool _usedViewSave;
        private static bool _active;

        public static JToken Start(JObject a, Scene scene, PendingCommand p)
        {
            if (_active) throw new Exception("a render job is already running");
            if (scene == null) throw new Exception("no editor scene is open");
            int w = a["width"] != null ? (int)a["width"] : 1280;
            int h = a["height"] != null ? (int)a["height"] : 720;
            if (w < 1 || w > 4096 || h < 1 || h > 4096) throw new Exception("width/height must be 1..4096");
            Vec3 pos = Vec((JToken)a["position"]);
            Vec3 target = Vec((JToken)a["target"]);
            float fov = a["fov_deg"] != null ? (float)a["fov_deg"] : 45f;
            if (fov <= 1f || fov >= 170f) throw new Exception("fov_deg must be between 1 and 170");
            string path = (string)a["path"];
            if (string.IsNullOrEmpty(path) || !System.IO.Path.IsPathRooted(path) ||
                !path.EndsWith(".png", StringComparison.OrdinalIgnoreCase))
                throw new Exception("path must be an absolute .png path");
            string dir = System.IO.Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            if (File.Exists(path)) File.Delete(path);

            try
            {
                _cam = Camera.CreateCamera();
                _cam.LookAt(pos, target, Vec3.Up);
                _cam.SetFovVertical(fov * (float)Math.PI / 180f, w / (float)h, 0.1f, 5000f);
                _tex = Texture.CreateRenderTarget("bl_bridge_rt", w, h, false, false, false, false);
                _view = SceneView.CreateSceneView();
                _view.SetScene(scene);
                _view.SetRenderTarget(_tex);
                _view.SetAutoDepthTargetCreation(true);
                _view.SetSceneUsesSkybox(true);
                _view.SetSceneUsesShadows(true);
                _view.SetRenderWithPostfx(true);
                _view.SetPostfxFromConfig();
                _view.SetDoQuickExposure(true);
                _view.SetClearColor(0xFF000000u);
                _view.SetCamera(_cam);
                _view.SetEnable(true);
            }
            catch
            {
                Cleanup();
                throw;
            }
            _p = p;
            _scenePtr = scene.Pointer;
            _path = path;
            _w = w; _h = h;
            _phase = 0; _frames = 0; _ready = 0; _phaseFrames = 0; _lastSize = -1; _lastFrameNo = -1;
            _usedViewSave = false;
            _startedUtc = DateTime.UtcNow;
            _active = true;
            BridgeLog.Write("render_view started " + w + "x" + h + " -> " + path);
            return BridgeCore.Deferred;
        }

        public static void Tick(Scene scene)
        {
            if (!_active) return;
            try
            {
                int frameNo = Utilities.EngineFrameNo;
                if (frameNo == _lastFrameNo) return;
                _lastFrameNo = frameNo;

                if (_p != null && _p.Cancelled) { BridgeLog.Write("render_view cancelled by timeout"); Finish(null, "cancelled"); return; }
                if (scene == null || scene.Pointer != _scenePtr) { Finish(null, "scene changed during render"); return; }

                _frames++;
                if (_frames > 300) { Finish(null, "render timed out after 300 frames"); return; }

                if (_phase == 0)
                {
                    _view.SetCamera(_cam);
                    if (_view.ReadyToRender() && Utilities.GetNumberOfShaderCompilationsInProgress() == 0) _ready++;
                    if (_ready >= 8)
                    {
                        _tex.SaveToFile(_path, false);
                        BridgeLog.Write("render_view: texture save requested at frame " + _frames);
                        _phase = 1; _phaseFrames = 0; _lastSize = -1;
                    }
                }
                else if (_phase == 1)
                {
                    _phaseFrames++;
                    if (FileStable(_path)) { Finish("texture", null); return; }
                    if (_phaseFrames >= 30)
                    {
                        BridgeLog.Write("render_view: texture save produced no file, trying view save");
                        _view.SetFileTypeToSave(View.TextureSaveFormat.TextureTypePng);
                        _view.SetFilePathToSaveResult(_path);
                        _view.SetSaveFinalResultToDisk(true);
                        _usedViewSave = true;
                        _phase = 2; _phaseFrames = 0; _lastSize = -1;
                    }
                }
                else
                {
                    _phaseFrames++;
                    if (FileStable(_path)) { Finish("view", null); return; }
                    string alt = NewPngInDir();
                    if (alt != null && FileStable(alt)) { _path = alt; Finish("view", null); return; }
                    if (_phaseFrames >= 60) Finish(null, "render produced no file");
                }
            }
            catch (Exception e)
            {
                Finish(null, e.GetType().Name + ": " + e.Message);
            }
        }

        private static bool FileStable(string path)
        {
            if (!File.Exists(path)) return false;
            long size = new FileInfo(path).Length;
            bool stable = size > 0 && size == _lastSize;
            _lastSize = size;
            return stable;
        }

        private static string NewPngInDir()
        {
            string dir = System.IO.Path.GetDirectoryName(_path);
            string best = null;
            DateTime bestTime = _startedUtc;
            foreach (string f in Directory.GetFiles(dir, "*.png"))
            {
                DateTime t = File.GetLastWriteTimeUtc(f);
                if (t >= bestTime) { bestTime = t; best = f; }
            }
            return best;
        }

        private static void Finish(string method, string error)
        {
            PendingCommand p = _p;
            string path = _path;
            int frames = _frames, w = _w, h = _h;
            try { Cleanup(); }
            finally
            {
                _active = false;
                _p = null;
                if (p != null)
                {
                    if (!p.Cancelled)
                    {
                        if (error == null)
                        {
                            JObject o = new JObject();
                            o["path"] = path; o["width"] = w; o["height"] = h; o["frames"] = frames; o["method"] = method;
                            p.Response = BridgeServer.Reply(p.Id, true, o, null);
                        }
                        else p.Response = BridgeServer.Reply(p.Id, false, null, error);
                    }
                    p.Done.Set();
                }
                BridgeLog.Write("render_view " + (error == null ? "ok via " + method : "error " + error) + ", frames=" + frames);
            }
        }

        private static void Cleanup()
        {
            try { if (_view != null && _usedViewSave) _view.SetSaveFinalResultToDisk(false); } catch (Exception e) { BridgeLog.Write("cleanup: " + e.Message); }
            try { if (_view != null) _view.SetEnable(false); } catch (Exception e) { BridgeLog.Write("cleanup: " + e.Message); }
            try { if (_view != null) _view.AddClearTask(true); } catch (Exception e) { BridgeLog.Write("cleanup: " + e.Message); }
            try { if (_tex != null) _tex.ReleaseAfterNumberOfFrames(3); } catch (Exception e) { BridgeLog.Write("cleanup: " + e.Message); }
            _view = null; _tex = null; _cam = null;
        }

        private static Vec3 Vec(JToken t)
        {
            JArray arr = t as JArray;
            if (arr == null || arr.Count != 3) throw new Exception("expected [x, y, z]");
            return new Vec3((float)arr[0], (float)arr[1], (float)arr[2]);
        }
    }
}
