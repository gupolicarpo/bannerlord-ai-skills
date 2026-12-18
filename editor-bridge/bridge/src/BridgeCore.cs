using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;
using TaleWorlds.Engine;
using Path = System.IO.Path;
using TaleWorlds.Library;
using TaleWorlds.MountAndBlade;

namespace BLEditorBridge
{
    public static class BridgeCore
    {
        public const string LoaderVersion = "0.4.0";
        public static readonly JToken Deferred = new JObject();
        public static int Ticks;
        public static string LastSource = "none";
        private static bool _firstApp, _firstAnchor, _initDone;
        private static IBridgeHandler _handler;
        private static string _commandsPath;
        private static DateTime _loadedStamp;
        private static long _loadedSize = -1;
        private static int _sinceCheck;

        public static void Pump(string source, Scene fallback)
        {
            try
            {
                Ticks++;
                LastSource = source;
                if (source == "app" && !_firstApp) { _firstApp = true; BridgeLog.Write("First app tick"); }
                if (source == "anchor" && !_firstAnchor) { _firstAnchor = true; BridgeLog.Write("First anchor tick"); }

                Scene scene = MBEditor._editorScene ?? fallback;
                CheckReload();
                if (_handler != null)
                {
                    try { _handler.Tick(scene); }
                    catch (Exception e) { BridgeLog.Write("handler Tick error: " + e.GetType().Name + ": " + e.Message); }
                }
                PendingCommand p;
                int count = 0;
                while (count < 16 && BridgeServer.Queue.TryDequeue(out p))
                {
                    count++;
                    if (p.Cancelled) continue;
                    Stopwatch sw = Stopwatch.StartNew();
                    try
                    {
                        JToken result;
                        if (p.Cmd == "ping") result = Ping(scene);
                        else if (_handler == null) throw new Exception("commands DLL not loaded (see bridge_log)");
                        else result = _handler.Execute(p.Cmd, p.Args, scene, p);
                        if (ReferenceEquals(result, Deferred)) continue;
                        p.Response = BridgeServer.Reply(p.Id, true, result, null);
                        BridgeLog.Write("cmd " + p.Cmd + " ok " + sw.ElapsedMilliseconds + " ms");
                    }
                    catch (Exception e)
                    {
                        string err = e.GetType().Name + ": " + e.Message;
                        p.Response = BridgeServer.Reply(p.Id, false, null, err);
                        BridgeLog.Write("cmd " + p.Cmd + " error " + err + " " + sw.ElapsedMilliseconds + " ms");
                    }
                    p.Done.Set();
                }
            }
            catch (Exception e)
            {
                BridgeLog.Write("Pump error: " + e.GetType().Name + ": " + e.Message);
            }
        }

        private static JToken Ping(Scene scene)
        {
            JObject o = new JObject();
            o["version"] = LoaderVersion;
            o["handler_version"] = _handler != null ? _handler.Version : null;
            o["scene"] = scene != null ? scene.GetName() : null;
            o["ticks"] = Ticks;
            o["tick_source"] = LastSource;
            o["edit_mode"] = MBEditor.IsEditModeOn;
            o["config"] = Common.ConfigName;
            return o;
        }

        private static string ResolvePath()
        {
            try
            {
                string dll = Assembly.GetExecutingAssembly().Location;
                string moduleRoot = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(dll), "..", ".."));
                string cfg = Path.Combine(moduleRoot, "bridge_commands_path.txt");
                if (File.Exists(cfg))
                {
                    string line = File.ReadAllLines(cfg).Select(l => l.Trim()).FirstOrDefault(l => l.Length > 0);
                    if (!string.IsNullOrEmpty(line)) return line;
                }
            }
            catch (Exception e) { BridgeLog.Write("path config error: " + e.Message); }
            // Default: commands DLL inside the module folder (<module>/commands/). bridge_commands_path.txt can point
            // to a DLL outside the game (e.g. your build output) to hot-reload commands while the Kit is open.
            try
            {
                string dll = Assembly.GetExecutingAssembly().Location;
                string moduleRoot = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(dll), "..", ".."));
                return Path.Combine(moduleRoot, "commands", "BLEditorBridge.Commands.dll");
            }
            catch { return "BLEditorBridge.Commands.dll"; }
        }

        // Main thread only. Reloads only when the timestamp or size of the commands DLL changed, never on a network command.
        private static void CheckReload()
        {
            if (_initDone && ++_sinceCheck < 30) return;
            _sinceCheck = 0;
            if (!_initDone)
            {
                _initDone = true;
                _commandsPath = ResolvePath();
                AppDomain.CurrentDomain.AssemblyResolve += (s, e) =>
                    new AssemblyName(e.Name).Name == "BLEditorBridge" ? typeof(BridgeCore).Assembly : null;
            }
            try
            {
                if (_handler != null && _handler.Busy) return;
                if (!File.Exists(_commandsPath)) return;
                FileInfo fi = new FileInfo(_commandsPath);
                if (fi.LastWriteTimeUtc == _loadedStamp && fi.Length == _loadedSize) return;
                if (fi.Length == 0) return;
                byte[] dll = File.ReadAllBytes(_commandsPath);
                string pdbPath = Path.ChangeExtension(_commandsPath, ".pdb");
                byte[] pdb = File.Exists(pdbPath) ? File.ReadAllBytes(pdbPath) : null;
                Assembly asm = pdb != null ? Assembly.Load(dll, pdb) : Assembly.Load(dll);
                Type t = asm.GetTypes().FirstOrDefault(x => x.IsClass && !x.IsAbstract && typeof(IBridgeHandler).IsAssignableFrom(x));
                if (t == null) throw new Exception("no IBridgeHandler implementation found in " + _commandsPath);
                IBridgeHandler h = (IBridgeHandler)Activator.CreateInstance(t);
                _handler = h;
                _loadedStamp = fi.LastWriteTimeUtc;
                _loadedSize = fi.Length;
                BridgeLog.Write("commands loaded v" + h.Version + " from " + _commandsPath);
            }
            catch (Exception e)
            {
                BridgeLog.Write("commands load failed (keeping previous handler): " + e.GetType().Name + ": " + e.Message);
                // remember the stamp so a broken file is not retried every 30 frames
                try { FileInfo fi = new FileInfo(_commandsPath); _loadedStamp = fi.LastWriteTimeUtc; _loadedSize = fi.Length; } catch { }
            }
        }
    }
}
