using System;
using System.IO;

namespace BLEditorBridge
{
    public static class BridgeLog
    {
        private static readonly object Lock = new object();
        private static string _path;

        public static string PathOf
        {
            get
            {
                if (_path == null)
                {
                    string dir = Path.Combine(Path.GetTempPath(), "bl_editor_bridge");
                    _path = Path.Combine(dir, "bridge.log");
                }
                return _path;
            }
        }

        public static void Write(string message)
        {
            try
            {
                lock (Lock)
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(PathOf));
                    File.AppendAllText(PathOf, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff") + " " + message + Environment.NewLine);
                }
            }
            catch { }
            try { TaleWorlds.Library.Debug.Print("[BLEditorBridge] " + message); } catch { }
        }
    }
}
